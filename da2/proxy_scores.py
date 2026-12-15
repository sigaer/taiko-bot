"""Use native score acquisition with an independently verified proxy grant."""
import base64
from hashlib import sha256
import json
import os
from uuid import uuid4

from . import runtime, hiroba
from .bot_proxy import authorize, Denied
from .proxy_bindings import receipt, _lock, _read, _apply, _payload, check_members


def credentials(actor, scope, sid):
    with runtime.session('principal') as cur:
        authorize(cur, actor, scope, None, sid, 'hiroba' if scope == 'hiroba_sync' else None)
        cur.execute('SELECT ref,blob FROM principal.proxy_credential(%s::jsonb,%s,NULL,%s)',
                    (json.dumps(actor), scope, sid))
        return hiroba._decode(sid, cur.fetchone())


def status(actor, sid):
    return dict(ok=True, taikoId=sid, hasCredentials=bool(credentials(actor, 'hiroba_credential_status', sid)))


def bind(actor, body):
    from taiko_bot.runtime.player.center.hiroba.private_credentials import run_private_credentials, CredentialWorkerError
    from .proxy_bindings import principal
    p = principal(body) if body['principal'] else None
    target = body['target'] or None
    request = dict(operationId=body['id'], target=target or '', principal=p or '',
                   email=body['email'], password=body['password'])
    with runtime.session('principal') as cur:
        grant = authorize(cur, actor, 'hiroba_bind', p, target, 'hiroba')
    intent = run_private_credentials(dict(request, mode='fingerprint'))['intentHash']
    with runtime.session('principal') as cur:
        if p:
            _lock(cur, p)
        authorize(cur, actor, 'hiroba_bind', p, target, 'hiroba', grant)

        def save():
            try:
                found = run_private_credentials(dict(request, mode='discover'))
            except CredentialWorkerError:
                raise Denied(502, 'Hiroba 登录失败，请检查邮箱、密码和账号。') from None
            ids = found['taikoIds']
            for sid in ids:
                authorize(cur, actor, 'hiroba_bind', p, sid, 'hiroba', grant)
            if p:
                rows, virtual = _read(cur, p)
                check_members(cur, actor, grant, 'hiroba_bind', p, rows)
                for sid in ids:
                    _apply(cur, p, rows, virtual, 'upsert', sid, 'hiroba', False, postgres=True)
                    cur.execute('UPDATE principal.bind SET visible=0 WHERE qq=%s AND id=%s', (p, sid))
                    rows, virtual = _read(cur, p)
                if ids:
                    preferred = next(i for i, row in enumerate(rows, 1) if row.identity == ids[0])
                    _apply(cur, p, rows, virtual, 'switch', preferred, None, False, postgres=True)
            for sid in sorted(ids):
                doc = json.dumps(dict(taiko_no=sid, email=body['email'], password_enc=found['passwordEnc'])).encode()
                ref = 'da2-hiroba-' + sha256(doc).hexdigest()
                cur.execute('SELECT principal.proxy_store(%s::jsonb,%s,%s,%s,%s)',
                            (json.dumps(actor), p, sid, ref, hiroba.transform('encrypt', ref, doc)))
            return ids

        ids = receipt(cur, actor, 'hiroba_bind', p or '', grant, body['id'], intent, save)
        for sid in ids:
            authorize(cur, actor, 'hiroba_bind', p, sid, 'hiroba', grant)
        result = None
        if p and ids:
            rows, virtual = _read(cur, p)
            check_members(cur, actor, grant, 'hiroba_bind', p, rows)
            result = _payload(p, (rows, virtual), cur)
        return dict(ok=True, taikoIds=ids, bind=result)


def begin(repo):
    actor, provider = repo.proxy_actor
    repo._check_access(True)
    baseline = repo.sealed
    repo.cursor.execute("SELECT score.admit_proxy(%s::jsonb,%s,%s)",
                        (json.dumps(actor), provider, repo.identity))
    kind, = repo.cursor.fetchone()
    if kind == "new":
        repo.adopt()
    elif kind == "current_only":
        if not baseline:
            raise ValueError("Missing source baseline")
        repo.sealed = None
        repo.append(dict(schema=1, identity=repo.identity, sequence=0, commitId=uuid4().hex,
                         files={"current": {k: baseline[k] for k in ("sha256", "bytes")}},
                         fileMtimes={"current": baseline["mtime"]}, fileCtimes={"current": baseline["ctime"]}), None)


def update(actor, body):
    from taiko_bot.runtime.player.center.source_mutation import AuthorizedPublicationStore
    from taiko_bot.runtime.player.center.update_comparison import capture_previous_userdata, dan_promotion
    from taiko_bot.runtime.player.center.draw_dress import render_update_changes_image
    from taiko_bot.services.sync_dispatch_server import refresh_userdata_from_wahlap, write_local_snapshot

    sid, provider = body['source'], body['platform']
    if provider not in ('wahlap', 'hiroba') or not isinstance(sid, str) or not sid.isascii() or not sid.isdecimal():
        raise Denied(400, '成绩账号标识无效。')
    scope = 'wahlap_update' if provider == 'wahlap' else 'hiroba_sync'
    with runtime.session('principal') as cur:
        grant = authorize(cur, actor, scope, None, sid, provider)
    if provider == 'hiroba':
        email, password = body['email'].strip(), body['password'].strip()
        if not email or not password:
            saved = credentials(actor, scope, sid)
            if not saved:
                raise Denied(409, '未找到已保存的 Hiroba 凭据。')
            email, password = saved
    store = AuthorizedPublicationStore(os.getenv('TAIKO_USERDATA_DIR') or '/tmp/da2/userdata', sid)
    store.repository.proxy_actor = (actor, provider)

    def prove():
        store._require_lock(write=True)
        authorize(store.repository.cursor, actor, scope, None, sid, provider, grant)

    image = promotion = None
    with store.exclusive():
        store.authorize = prove
        prove()
        previous = capture_previous_userdata(store) if provider == 'wahlap' or body['includeImage'] else None
        if provider == 'wahlap':
            refresh_userdata_from_wahlap(sid, publication_store=store)
            current = store.reader().document()
            promotion = dan_promotion(previous, current)
            write_local_snapshot(sid, current, publication_store=store)
        else:
            from taiko_bot.runtime.player.center.hiroba.sync import sync_hiroba_userdata
            result = sync_hiroba_userdata(email, password, taiko_no=sid, publication_store=store)
            if result != sid:
                raise Denied(502, 'Hiroba 成绩账号不匹配。')
        prove()
        reader = store.reader()
        userdata = reader.document()
        if body['includeImage']:
            try:
                image = render_update_changes_image(int(sid), show_all=body['showAll'], score_view=reader,
                                                    previous_userdata=previous)
                if not isinstance(image, bytes) or not 0 < len(image) <= 16 * 1024**2:
                    image = None
            except Exception:
                image = None
        prove()
    description = '更新成功，成绩已写入中心设备。' if provider == 'wahlap' else 'Hiroba 更新成功，成绩已写入中心设备。'
    prefix = 'update' if provider == 'wahlap' else 'hiroba-update'
    return dict(ok=True, taikoId=sid, source=provider, message=description, userdata=userdata,
                imageBase64=base64.b64encode(image).decode() if image else None,
                imageMimeType='image/png' if image else None,
                imageFilename=f'taiko-{prefix}-{sid}.png' if image else None,
                **({'danPromotion': promotion} if promotion else {}))
