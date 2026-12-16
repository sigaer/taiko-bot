"""Use native score acquisition with an independently verified proxy grant."""
import base64
import json
import os

from . import runtime, hiroba
from .bot_proxy import authorize, Denied
from .proxy_bindings import receipt, _lock, _read, _apply, _payload, check_members


def credentials(actor, scope, sid):
    with runtime.session('principal') as cur:
        authorize(cur, actor, scope, None, sid, 'hiroba' if scope == 'hiroba_sync' else None)
        cur.execute('SELECT ref,blob FROM principal.proxy_credential(%s::jsonb,%s,NULL,%s)',
                    (json.dumps(actor), scope, sid))
        envelope = cur.fetchone()
    return hiroba._decode(sid, envelope)


def status(actor, sid):
    return dict(ok=True, taikoId=sid, hasCredentials=bool(credentials(actor, 'hiroba_credential_status', sid)))


def _save_cards(cur, actor, grant, p, sealed):
    ids = list(sealed)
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
        cur.execute('SELECT principal.proxy_store(%s::jsonb,%s,%s,%s,%s)',
                    (json.dumps(actor), p, sid, *sealed[sid]))
    return ids


def bind(actor, body):
    from taiko_bot.runtime.player.center.hiroba.private_credentials import run_private_credentials, CredentialWorkerError
    from .proxy_bindings import principal
    from .db import transaction
    from .ops.production import validate
    p = principal(body) if body['principal'] else None
    target = body['target'] or None
    request = dict(operationId=body['id'], target=target or '', principal=p or '',
                   email=body['email'], password=body['password'])

    intent = run_private_credentials(dict(request, mode='fingerprint'))['intentHash']
    # Only equal request IDs wait for each other during the remote login.
    # The session lock is cleared on pool return, including on exceptions.
    with runtime.dedicated('principal') as conn:
        with transaction(conn, 'principal') as cur:
            validate(cur, 'principal', write=True)
            cur.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))', ('hiroba-login/' + body['id'],))
            grant = authorize(cur, actor, 'hiroba_bind', p, target, 'hiroba')
            args = (actor, 'hiroba_bind', p or '', grant, body['id'], intent)
            prior = receipt(cur, *args, None)
        if prior is None:
            try:
                found = run_private_credentials(dict(request, mode='discover'))
            except CredentialWorkerError:
                raise Denied(502, 'Hiroba 登录失败，请检查邮箱、密码和账号。') from None
            sealed = hiroba.seal_credentials(found['taikoIds'], body['email'], found['passwordEnc'])

        with transaction(conn, 'principal') as cur:
            validate(cur, 'principal', write=True)
            if p:
                _lock(cur, p)
            authorize(cur, actor, 'hiroba_bind', p, target, 'hiroba', grant)

            ids = prior
            if ids is None:
                ids = receipt(cur, *args, lambda: _save_cards(cur, actor, grant, p, sealed))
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
    repo.cursor.execute("SELECT score.admit_proxy(%s::jsonb,%s,%s)",
                        (json.dumps(actor), provider, repo.identity))
    kind, = repo.cursor.fetchone()
    repo.activate(kind)


def update(actor, body, *, cache_root=None):
    from taiko_bot.runtime.player.center.source_mutation import AuthorizedPublicationStore
    from taiko_bot.runtime.player.center.update_comparison import capture_previous_userdata, changes_image, dan_promotion
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from . import wahlap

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

    with runtime.session('score', readonly=True) as cur:
        baseline = store.repository.current_digest(cur)
    if cache_root is not None:
        from .runtime_score_sync import _claim, _finish

        intent = json.dumps([actor['userId'], sid, provider, grant]).encode()
        op = _claim('source-update', body['operationId'], intent)
    try:
        if provider == 'wahlap':
            data, notify = wahlap.fetch_for_bot(sid), None
        else:
            data, notify = hiroba.fetch(sid, (email, password))
    except hiroba.IncompleteScores:
        if cache_root is not None:
            with runtime.session("score") as cur:
                _finish(cur, op)
        raise Denied(502, str(hiroba.IncompleteScores(first=baseline is None))) from None
    except Exception:
        raise Denied(502, '上游成绩拉取失败，原成绩已保留。') from None

    image = promotion = None
    with store.exclusive():
        store.authorize = prove
        prove()
        previous = capture_previous_userdata(store) if provider == 'wahlap' or body['includeImage'] else None
        store.repository.check_observation(baseline)
        save_userdata(sid, data, source=provider, publication_store=store, on_commit=notify)
        prove()
        reader = store.reader()
        userdata = reader.document()
        if provider == 'wahlap':
            promotion = dan_promotion(previous, userdata)
        current = reader.normalize(userdata) if body['includeImage'] else None
        if cache_root is not None:
            publication = reader.publication
            _finish(store.repository.cursor, op)
        prove()
    if body['includeImage']:
        image = changes_image(sid, body['showAll'], previous, current_userdata=current)
        # Another request may revoke the session or change the binding during rendering.
        with runtime.session('principal') as cur:
            authorize(cur, actor, scope, None, sid, provider, grant)
    if cache_root is not None:
        from taiko_bot.runtime.player.center.source_mutation import private_result

        return private_result(body, publication, image, promotion, cache_root)
    description = '更新成功，成绩已写入中心设备。' if provider == 'wahlap' else 'Hiroba 更新成功，成绩已写入中心设备。'
    prefix = 'update' if provider == 'wahlap' else 'hiroba-update'
    return dict(ok=True, taikoId=sid, source=provider, message=description, userdata=userdata,
                imageBase64=base64.b64encode(image).decode() if image else None,
                imageMimeType='image/png' if image else None,
                imageFilename=f'taiko-{prefix}-{sid}.png' if image else None,
                **({'danPromotion': promotion} if promotion else {}))


def account_sync(actor, request, *, replay):
    """Viewer-owned Hiroba pull. Only the Bot principal can use this credential."""
    from datetime import datetime, timezone
    from taiko_bot.runtime.player.center import account_sync as service
    from taiko_bot.runtime.player.center.source_mutation import AuthorizedPublicationStore
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from . import runtime_score_sync as sync

    user, sid = request["userId"], request["binding"]["taiko_id"]
    key, digest = request["requestId"], request["requestHash"]
    if not actor.get("session") or actor.get("tokenId") or user != actor["userId"]:
        raise Denied()
    if replay:
        with runtime.session("principal") as cur:
            authorize(cur, actor, "hiroba_sync", None, sid, "hiroba", "owner")
            cur.execute("""SELECT result FROM principal.bot_proxy_receipt
                WHERE run_id=%s AND operation='hiroba_sync' AND request_id=%s AND actor_id=%s
                  AND principal=%s AND intent=%s""", (runtime.run_id(), key, user, sid, digest))
            prior = cur.fetchone()
            return prior[0] if prior else None

    binding, digest = service.validate_sync_request(request)
    ids = request["targetIds"]
    targets = service.dispatcher.get_target_map()
    if binding.source != "hiroba" or any(k not in targets or targets[k].kind != "local" for k in ids):
        raise Denied()
    store = AuthorizedPublicationStore(os.getenv("TAIKO_USERDATA_DIR") or "/tmp/da2/userdata", sid)
    repo = store.repository
    repo.proxy_actor = (actor, "hiroba")

    def prove(cur):
        authorize(cur, actor, "hiroba_sync", None, sid, "hiroba", "owner")
        sync._authorize(cur, request, binding, digest)

    with runtime.session("score") as cur:
        prove(cur)
        baseline = repo.current_digest(cur)
    op = sync._claim("score-sync", key, digest.encode())

    def complete(cur, result):
        prove(cur)
        sync._finish(cur, op)
        result["completedAt"] = datetime.now(timezone.utc).isoformat()
        # Both roles already belong to this service. The small proxy receipt
        # and the score commit must survive (or roll back) together.
        cur.execute("SET LOCAL ROLE da2_principal_app")
        cur.execute("""INSERT INTO principal.bot_proxy_receipt
            (run_id,request_id,principal,operation,actor_id,intent,result)
            VALUES (%s,%s,%s,'hiroba_sync',%s,%s,%s)""",
            (runtime.run_id(), key, sid, user, digest, json.dumps(result)))
        cur.execute("SET LOCAL ROLE da2_score_app")
        return result

    try:
        saved = credentials(actor, "hiroba_sync", sid)
        data, notify = hiroba.fetch(sid, saved)
    except Exception as error:
        message = (str(hiroba.IncompleteScores(first=baseline is None))
                   if isinstance(error, hiroba.IncompleteScores)
                   else "Hiroba 拉取失败，请检查公开设置或已保存的登录凭据。")
        with runtime.session("score") as cur:
            return complete(cur, service.failed_result(ids, service.AccountSyncError(
                502, "hiroba_sync_failed", message)))
    with store.exclusive():
        cur = repo.cursor
        store.authorize = lambda: prove(cur)
        prove(cur)
        repo.require_active_writer()
        if repo.current_digest(cur) != baseline:
            return complete(cur, service.failed_result(ids, service.AccountSyncError(
                409, "score_changed", "拉取期间成绩已变化，已保留最新成绩。")))
        save_userdata(sid, data, source="hiroba", on_commit=notify, publication_store=store)
        return complete(cur, sync.local_outcome(store, ids, targets))
