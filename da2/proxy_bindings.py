"""PG proxy operations share native locks, QQ proofs and token generation."""
from hashlib import sha256
import json
import re

from taiko_bot.runtime.player.center.bot_binding_mutation import _read, _apply
from taiko_bot.runtime.player.center.viewer_qq_migration import _payload
from . import runtime
from .runtime_score_binding import _lock, manage
from .bot_proxy import authorize, Denied

SCOPES = dict(read='bind_read', upsert='bind_write', current='bind_current',
              remove='bind_remove', visibility='bind_visibility')


def principal(body):
    p = body.get('principal')
    if not isinstance(p, str) or not re.fullmatch(r'(?:[0-9]{1,128}|onebot_v11:[0-9]{1,128}|qq_official:[A-Za-z0-9_-]{1,128})', p.strip()):
        raise Denied(400, '身份标识无效。')
    return p.strip()


def check_members(cur, actor, grant, scope, p, rows):
    if grant.startswith('service/'):
        for row in rows:
            authorize(cur, actor, scope, p, row.identity, expected=grant)


def receipt(cur, actor, scope, p, grant, key, body, operation):
    """Idempotent write receipts contain effects only, never tokens or passwords."""
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key):
        raise Denied(400, '请求标识无效。')
    data = json.dumps([actor, p, grant, scope, body], sort_keys=True)
    intent = sha256(data.encode()).hexdigest()
    cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('bot-proxy/' + key,))
    cur.execute('SELECT intent,result FROM principal.bot_proxy_receipt WHERE run_id=%s AND request_id=%s',
                (runtime.run_id(), key))
    prior = cur.fetchone()
    if prior:
        if prior[0] != intent:
            raise Denied(409, '请求标识已用于其他操作。')
        return prior[1]
    if operation is None:  # Check for a completed login before contacting Hiroba.
        return None
    effect = operation()
    cur.execute('''INSERT INTO principal.bot_proxy_receipt
                   (run_id,request_id,principal,operation,actor_id,intent,result)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)''',
                (runtime.run_id(), key, p, scope, actor['userId'], intent, json.dumps(effect)))
    return effect


def _change(cur, p, body, rows, virtual):
    action, sid = body['action'], body['sourceId']
    args = (cur, p, rows, virtual)
    if action == 'upsert':
        _apply(*args, 'upsert', sid, body['platform'], False, postgres=True)
        cur.execute('UPDATE principal.bind SET visible=%s WHERE qq=%s AND id=%s', (body['visible'], p, sid))
    if action == 'current':
        slot = body['slot']
        if slot == 0:
            if sum(r.source != 'manual' for r in rows) < 2:
                raise Denied(409, '至少需要 2 个 CN/JP 账号才能使用 u0。')
        else:
            slot = next((i for i, row in enumerate(rows, 1) if row.slot == slot), None)
            if slot is None:
                raise Denied(404, '未找到该槽位。')
        _apply(*args, 'switch', slot, None, False, postgres=True)
    if action == 'visibility':
        _apply(*args, 'visibility', body['visible'], None, False, postgres=True)
        return dict(kind='visibility', matched=len(rows))
    if action == 'remove':
        index = next((i for i, r in enumerate(rows) if r.identity == sid), None)
        if index is None:
            raise Denied(404, '当前未绑定该鼓众广场ID。')
        if rows[index].source == 'manual':
            raise Denied(403, '手动账号请使用“解绑空白账号”或“永久删除空白账号”。')
        confirm = len(rows) == 1 and not body['forceLast']
        if not confirm:
            _apply(*args, 'remove', 'u'+str(index+1), None, True, postgres=True)
            if rows[index].current and index and len(rows) > 1:
                new, merged = _read(cur, p)
                if not merged:
                    _apply(cur, p, new, False, 'switch', min(index+1, len(new)), None, False, postgres=True)
        return dict(kind='remove', removed=not confirm, needsConfirmation=confirm, targetTaikoId=sid)


def binding(actor, body, raw=False):
    p = principal(body)
    action = 'read' if raw else body['action']
    scope = SCOPES[action]
    provider = body.get('platform')
    if action == 'upsert' and provider not in ('wahlap', 'hiroba'):
        raise Denied()
    with runtime.session('principal') as cur:
        _lock(cur, p)
        grant = authorize(cur, actor, scope, p, body.get('sourceId'), provider)
        rows, virtual = _read(cur, p)
        check_members(cur, actor, grant, scope, p, rows)
        if raw:
            return dict(virtual=virtual, rows=[dict(row_id=str(row.row_id), qq=p, id=row.identity,
                        visible=row.visible, slot_index=row.slot, is_current=row.current,
                        source=row.source) for row in rows])
        effect = None
        if action != 'read':
            effect = receipt(cur, actor, scope, p, grant, body['id'], body,
                             lambda: _change(cur, p, body, rows, virtual))
            rows, virtual = _read(cur, p)
            check_members(cur, actor, grant, scope, p, rows)
        result = _payload(p, (rows, virtual), cur)
        if effect:
            result['operation'] = effect
        return result


def token(actor, body):
    p, sid = principal(body), body['sourceId']

    def verify(cur, binding):
        grant = authorize(cur, actor, 'score_token_issue', p, sid, binding.source)
        if grant.startswith('service/'):
            cur.execute('SELECT id FROM principal.bindings WHERE qq=%s', (p,))
            for other, in cur.fetchall():
                authorize(cur, actor, 'score_token_issue', p, other, expected=grant)

    result = manage(sid, p, 'issue', authorize=verify)
    return dict(ok=True, identityKey=p, taikoId=sid, token=result['token'], tokenMask=result['token_mask'])


def qq(actor, body):
    from taiko_bot.runtime.player.center.bot_qq_migration import (
        QqMigrationAuthorityError, issue_qq_migration_code, migrate_qq_bindings,
    )

    p, captured = principal(body), {}

    def verify(cur, data):
        try:
            grant = authorize(cur, actor, 'bind_migrate', p)
            if data:
                for rows, _ in data.values():
                    check_members(cur, actor, grant, 'bind_migrate', p, rows)
        except Denied as exc:
            # The migration transaction distinguishes an authorization denial
            # from an unknown commit outcome by the domain exception type.
            raise QqMigrationAuthorityError(exc.status) from None
        if data:
            captured.update(_payload(p, data[p], cur))

    if body['action'] == 'issue':
        code = issue_qq_migration_code(p, connection_factory=None, authorize=verify)
        return dict(ok=True, identityKey=p, qq=p.split(':')[1], code=code, expiresInSeconds=600)
    mutation = migrate_qq_bindings(body['qq'], p, code=body['code'], connection_factory=None, authorize=verify)
    return dict(**captured, operation=dict(kind='qq-migrate', qq=body['qq'],
                sourceCurrentId=mutation.source_current_id, firstBinding=mutation.first_binding, replayed=mutation.replayed))
