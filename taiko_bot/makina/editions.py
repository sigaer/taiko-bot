"""QQ type-2 delivers plain text. Resolve choices against one delivered business page.

New pages are looked up exclusively by the digest of the opaque QQ receipt.
Only contextual choices survive, without button labels, images or chat identities.
Nothing is actionable before the original delivery ACK. A restart needs no cache.
"""
from dataclasses import replace
from hashlib import sha256
import json

from taiko_bot.portfolio.acceptance import digest
from . import button_scope, checklist, collection, sharing
from .button_scope import StaleButton
from .button_metrics import correlate, mark
from .ledger import encode, publication
from .qq import Command, parse

TTL = 86400
PREFIX = 'book.page.'
REVISION = 'book.revision.'
GROUPS = {
    'quote': 'trade', 'purchase': 'trade', 'discard': 'trade',
    'equip': 'outfit', 'unequip': 'outfit', 'r2.takeoff': 'outfit',
    'r2.goal': 'goal', 'r2.goal_clear': 'goal', 'r2.habits': 'habits',
    'r2.nickname': 'nickname', 'focus': 'focus', 'intensity': 'intensity',
    'r2.favorite': 'favorite', 'r2.unfavorite': 'favorite',
    **dict.fromkeys(button_scope.EDIT_LIST, 'list'),
}


def _save(conn, player, name, value, now):
    conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                 'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                 (player, name, value, now))


def _versions(conn, player):
    return {name[len(REVISION):]: value for name, value in conn.execute(
        'SELECT name,value FROM makina_setting WHERE player=? AND name LIKE ?', (player, REVISION + '%'))}


def changed(conn, player, verb, outcome, state, now):
    """Include typed writes. A new quote or a rebuild can be byte-identical in the same second."""
    group = GROUPS.get(verb)
    if verb.startswith('r2.list_'):
        group = 'list' if state.get('list_subject') != 'list' else None
    if verb == 'quote' and outcome != 'confirm':
        group = None
    if group:
        _save(conn, player, REVISION + group, str(int(_versions(conn, player).get(group, 0)) + 1), now)


def _scope(grant, cmd):
    return digest([cmd.bot, cmd.conversation, grant.player_id, grant.source, grant.binding_observation, grant.binding_revision])


def _quote(conn, player):
    row = conn.execute('SELECT item_id,price,catalog_version FROM purchase_quote WHERE player=?', (player,)).fetchone()
    return digest([list(row), collection.available_sand(conn, player)]) if row else ''


def _ideas(conn, grant, now, rows):
    found = checklist.ideas(conn, grant, now, grant.display_charts, exclude={r['chart'] for r in rows})
    return {role: digest([item.number, item.chart, item.spec]) for role, item in found.items()}


def snapshot(conn, grant, cmd, state, now):
    """Capture basis in the very snapshot used to render the picture, before releasing the writer."""
    player = grant.player_id
    basis = dict(scope=_scope(grant, cmd), revisions=_versions(conn, player), at=now,
                 scores=digest(publication(grant)))
    feature = state.get('feature')
    if cmd.page_name in ('任务', '委托', '历史练习', '偏好', '适用目标', '方向', '强度') and grant._batch:
        basis['sheet'] = sheet(grant)
    if cmd.page_name in ('回忆卡', '收藏回忆', '取消收藏') and feature.get('memory'):
        memory = feature['memory']
        basis['memory'] = [memory.number, memory.revision]
    if cmd.page_name in ('适用目标', '回信', '自主练习', '结算') or cmd.preference == '挑首歌':
        rows = checklist.entries(conn, player)
        basis['listed'] = [r['target_id'] for r in rows]
        basis['full'] = len(rows) >= checklist.LIMIT
        basis['held'] = {r['chart']: button_scope.list_stamp([r]) for r in rows}
    if cmd.page_name in ('清单', '清空清单'):
        rows = checklist.entries(conn, player)
        basis.update(stamp=button_scope.list_stamp(rows), rows=[r['number'] for r in rows])
        if cmd.page_name == '清单' and len(rows) < checklist.LIMIT:
            basis['ideas'] = _ideas(conn, grant, now, rows)
    if cmd.page_name in ('回信', '月报') and feature.get('number'):
        basis['letter'] = [feature['kind'], feature['start'], state['visit_trace']['basis']['revision']]
        basis['back'] = f"makina {cmd.page_name} {feature['number']}"
    if cmd.verb == 'quote' and state['collection_outcome'] == 'confirm':
        basis['quote'] = _quote(conn, player)
    if cmd.verb == 'r2.share':
        basis['preview'] = cmd.attempt
    if cmd.verb == 'r2.cancel':
        basis['again'] = state.get('again', '')
    return basis


def record(basis, choices):
    # Store only the original facts needed by this page's actual choices.
    selected = {key: basis[key] for key in ('at', 'scope')}
    groups = set()
    for value in choices.values():
        if value == '推荐歌曲 换一批':
            selected.update(sheet=basis['sheet'], scores=basis['scores'])
            continue
        if value in ('查看清单', '保留清单', '取消兑换'):
            continue
        action = parse(value)
        verb = action.verb
        groups.add(GROUPS.get(verb))
        if verb == 'r2.list_add':
            if action.number:
                selected['held'] = basis['held']
                if 'back' in basis:
                    selected['back'] = basis['back']
            else:
                groups.add('list')
                selected['ideas'] = basis['ideas']
        if verb in ('r2.list_add', 'r2.review', 'r2.share', *button_scope.EDIT_LIST):
            selected['scores'] = basis['scores']
            if 'letter' in basis:
                selected['letter'] = basis['letter']
    if 'list' in groups:
        selected['stamp'] = basis['stamp']
    for key in ('memory', 'quote', 'preview'):
        if key in basis:
            selected[key] = basis[key]
    versions = {key: v for key, v in basis['revisions'].items() if key in groups}
    return encode(dict(selected, revisions=versions, choices=choices))


def signed(edition, reference, now):
    """Preserve transport ACK even when the response carried no usable card index."""
    if not edition or not reference:
        return ''
    correlate('to_card', reference)
    data = json.loads(edition)
    if not data['at'] <= now <= data['at'] + TTL:
        return ''
    return encode(dict(data, number='q' + reference))


def acknowledge(conn, player, encoded, now):
    data = json.loads(encoded)
    conn.execute('DELETE FROM makina_setting WHERE player=? AND name LIKE ? AND updated_at<?',
                 (player, PREFIX + '%', now - TTL))
    name = PREFIX + str(data['number'])
    # Never reassign an index, even after the first choice was consumed. Ambiguous
    # cards fail closed. This check and the delivery ACK share the growth writer.
    if isinstance(data['number'], str) and conn.execute(
            'SELECT 1 FROM makina_setting WHERE player=? AND name=?', (player, name)).fetchone():
        mark(collision=1, bound=0)
        _save(conn, player, name, '{}', now)
        return
    _save(conn, player, name, encoded, now)
    mark(bound=1)


class MissingReceipt(StaleButton):
    """A different process may still be committing the delivery."""


def _read(conn, grant, cmd, now):
    if not (conn and cmd.bot and cmd.conversation and cmd.edition and not cmd.button_ref):
        mark(lookup='invalid')
        raise StaleButton()
    row = conn.execute('SELECT value,updated_at FROM makina_setting WHERE player=? AND name=?',
                       (grant.player_id, PREFIX + str(cmd.edition))).fetchone()
    if not row:
        mark(lookup='absent')
        raise MissingReceipt()
    data = json.loads(row[0])
    if not data:
        mark(lookup='collision')
    elif data['scope'] != _scope(grant, cmd):
        mark(lookup='scope')
    elif row[1] > now or not data['at'] <= now <= data['at'] + TTL:
        mark(lookup='time')
    elif cmd.selection not in data['choices']:
        mark(lookup='choice')
    else:
        mark(lookup='found')
        return data
    raise StaleButton()


def resolve(ledger, grant, cmd, clock, request):
    """Retry only a missing ACK, outside any snapshot. Never use a different card."""
    from time import sleep
    from .interaction import contextual
    from . import visits
    delays = (0, .06, .18) if isinstance(cmd.edition, str) else (0,)
    for delay in delays:
        if delay:
            sleep(delay)
            mark(rechecked=1)
        try:
            with ledger.snapshot() as conn:
                if conn and request:
                    key = 'action/' + sha256(request.encode()).hexdigest()
                    if (visits.delivered(conn, grant.player_id, request) or conn.execute(
                            'SELECT 1 FROM makina_send_intent WHERE player=? AND event_key=?',
                            (grant.player_id, key)).fetchone()):
                        raise visits.Superseded()
                data = _read(conn, grant, cmd, int(clock()))
            break
        except MissingReceipt:
            if delay == delays[-1]:
                raise
    value = data['choices'][cmd.selection]
    if value == '查看清单':
        action = Command('清单')
    elif value == '推荐歌曲 换一批':
        action = Command('任务', 'rotate')
    elif value == '保留清单':
        action = Command('清单', 'retain')
    elif value == '取消兑换':
        action = Command('商店', 'discard')
    else:
        action = parse(value)
        if not action or not contextual(action) or action.button_ref or action.share_ref:
            raise StaleButton()
    confirm = action.verb in ('r2.confirm', 'r2.cancel')
    return replace(action, browse=action.verb in ('view', 'r2.review'), bot=cmd.bot, conversation=cmd.conversation, attempt=cmd.attempt,
                   edition=cmd.edition, selection=cmd.selection, back=data.get('back', ''),
                   share_ref=sharing._reference(data['preview']) if confirm else '')


def _check(conn, grant, cmd, now, data):
    player, verb = grant.player_id, cmd.verb
    role = verb == 'r2.list_add' and cmd.number is None
    group = 'list' if role else GROUPS.get(verb)
    if group and _versions(conn, player).get(group) != data['revisions'].get(group):
        raise StaleButton()
    if verb in ('r2.list_add', 'r2.share', 'r2.review', *button_scope.EDIT_LIST):
        if data['scores'] != digest(publication(grant)):
            raise StaleButton()
        if 'letter' in data:
            kind, start, revision = data['letter']
            row = conn.execute('SELECT revision FROM makina_review WHERE player=? AND kind=? AND start_at=?',
                               (player, kind, start)).fetchone()
            if not row or row[0] != revision:
                raise StaleButton()
    if 'memory' in data and verb in ('r2.favorite', 'r2.unfavorite', 'r2.share'):
        number, revision = data['memory']
        row = conn.execute('SELECT revision FROM personal_memory WHERE player=? AND number=?',
                           (player, number)).fetchone()
        if not row or number != cmd.number or revision != row[0]:
            raise StaleButton()
    if verb == 'r2.list_add' and cmd.number:
        if cmd.preference == '自主':
            row = conn.execute('SELECT chart FROM practice_event WHERE player=? AND id=?',
                               (player, cmd.number)).fetchone()
        else:
            row = conn.execute("SELECT json_extract(spec,'$.chart') FROM practice_target WHERE player=? AND id=?",
                               (player, cmd.number)).fetchone()
        if not row:
            raise StaleButton()
        current = {r['chart']: button_scope.list_stamp([r]) for r in checklist.entries(conn, player)}
        if current.get(row[0]) != data['held'].get(row[0]):
            raise StaleButton()
    if group == 'list':
        rows = checklist.entries(conn, player)
        if data.get('stamp') != button_scope.list_stamp(rows):
            raise StaleButton()
        if role and data.get('ideas') != _ideas(conn, grant, now, rows):
            raise StaleButton()
    if verb in ('purchase', 'discard') and not (data.get('quote') and data['quote'] == _quote(conn, player)):
        raise StaleButton()
    if verb in ('r2.confirm', 'r2.cancel'):
        pending = sharing._pending(conn, player)
        if (not pending or data.get('preview') != pending['preview'] or not sharing._matches(pending, grant, cmd)
                or not pending['at'] <= now <= pending['at'] + sharing.TTL
                or not sharing._acknowledged(conn, grant, pending, now)):
            raise StaleButton()


def consume(conn, grant, cmd, now):
    """Compare and consume under the business writer. Different QQ ids may be double taps."""
    data = _read(conn, grant, cmd, now)
    try:
        _check(conn, grant, cmd, now, data)
    except StaleButton:
        mark(validation='changed')
        raise
    mark(validation='ok')
    if cmd.verb in ('view', 'r2.review'):
        return
    if cmd.verb in ('purchase', 'discard', 'retain', 'r2.cancel', 'r2.confirm', 'r2.list_clear'):
        data['choices'].clear()
    else:
        del data['choices'][cmd.selection]
    if data['choices'] or isinstance(cmd.edition, str):
        _save(conn, grant.player_id, PREFIX + str(cmd.edition), encode(data), data['at'])
    else:
        conn.execute('DELETE FROM makina_setting WHERE player=? AND name=?', (grant.player_id, PREFIX + str(cmd.edition)))


def sheet(grant):
    current = grant._batch.held_receipt(growth=False)
    return digest(current) if current else ''


def rotation_offer(ledger, grant, cmd, now):
    """A new, independent choice. The failed press cannot authorize any rotation."""
    from . import visits
    if not grant._batch:
        return ''
    current = sheet(grant)
    if not current:
        return ''
    with ledger.snapshot() as conn:
        if not (conn and visits.ready(conn) and conn.execute(
                'SELECT 1 FROM player WHERE player=?', (grant.player_id,)).fetchone()):
            return ''
    grant.verify()
    basis = dict(at=now, scope=_scope(grant, cmd), scores=digest(publication(grant)),
                 sheet=current, revisions={})
    return record(basis, {'确认换批': '推荐歌曲 换一批'})


def claim_rotation(ledger, grant, cmd, request, clock):
    """Called inside the recommendation owner's existing lock, before the first send."""
    from . import visits
    from .request_identity import refused
    current = sheet(grant)
    with ledger.transaction(receipt=True, recheck=grant.verify) as conn:
        now, player = int(clock()), grant.player_id
        grant.verify()
        if (visits.delivered(conn, player, request) or refused(conn, request)
                or visits.prior_identity(conn, player, request, now)
                or not visits.claim_action(conn, player, request, cmd.attempt, now)):
            raise visits.Superseded()
        data = _read(conn, grant, cmd, now)
        if not current or current != data.get('sheet'):
            mark(validation='sheet_changed')
            raise StaleButton()
        if data['scores'] != digest(publication(grant)):
            mark(validation='scores_changed')
            raise StaleButton()
        consume(conn, grant, cmd, now)
        grant.verify()
