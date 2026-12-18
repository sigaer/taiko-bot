"""Owner-authorized sync to PostgreSQL. Viewer owns receipts, cooldown and log."""

import os
import re
from contextlib import contextmanager
from uuid import NAMESPACE_URL, uuid5

from taiko_bot.runtime.player.center import account_sync as service
from taiko_store import PublicationStore

from . import events, runtime


def _authorize(cursor, request, binding, digest):
    cursor.execute(
        "SELECT score.authorized_sync(%s,%s,%s,%s,%s,%s,%s)",
        (
            runtime.run_id(),
            request["requestId"],
            digest,
            request["userId"],
            int(binding.id),
            binding.taiko_id,
            binding.source,
        ),
    )
    if cursor.fetchone() != (True,):
        raise service.AccountSyncError(409, "profile_changed", "绑定或同步授权已变更，请重新加载。")


def dispatch(request, binding, digest, root):
    targets = service.dispatcher.get_target_map()
    ids = request["targetIds"]
    if any(key not in targets or targets[key].kind != "local" for key in ids):
        raise service.AccountSyncError(400, "invalid_targets", "同步目标无效。")
    request_id = request["requestId"]
    if os.environ.get("TAIKO_VIEWER_ACCOUNT_WORKER") == "1" and not request.get("credential"):
        raise service.AccountSyncError(403, "owner_required", "账号归属无效。")
    store = PublicationStore(root, binding.taiko_id)
    if request.get("credential"):
        if binding.source != "wahlap":
            raise service.AccountSyncError(409, "provider_mismatch", "请使用对应平台的同步服务。")
        return _viewer_sync(request, binding, digest, store, targets)

    with store.exclusive():
        cursor = store.repository.cursor
        _authorize(cursor, request, binding, digest)
        store.repository.require_active_writer()
        try:
            with _acquiring(cursor, "score-sync", request_id, digest.encode()):
                data, results = service._acquire_and_dispatch(store, ids)
                _authorize(cursor, request, binding, digest)
        except RequestConflict:
            raise conflict() from None
        return outcome(ids, data, results)


def outcome(ids, data, results):
    success = sum(bool(item["ok"]) for item in results)
    return {
        "status": "success" if success == len(ids) else "partial" if success else "failed",
        "targetIdsJson": service._json(ids),
        "resultsJson": service._json(results),
        "originalBytes": len(data.raw_buffer),
        "compressedBytes": len(data.compressed_buffer),
    }


def local_outcome(store, ids, targets):
    data = service.dispatcher.read_local_userdata(store.identity, publication_store=store)
    return outcome(ids, data, [service.dispatcher.local_result(targets[key], data) for key in ids])


def conflict():
    return service.AccountSyncError(409, "request_conflict", "同步请求已处理或结果待核对。")


def _viewer_sync(request, binding, digest, store, targets):
    from psycopg2.extras import Json
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from .ops import account_worker
    from . import wahlap

    repo, ids = store.repository, request["targetIds"]
    with runtime.session("score") as cur:
        account_worker.authorize(cur, request)
        _authorize(cur, request, binding, digest)
        previous = repo.current_digest(cur)
    token = account_worker.login()
    try:
        op = _claim("score-sync", request["requestId"], digest.encode())
    except RequestConflict:
        raise conflict() from None

    def complete(cur, result):
        _authorize(cur, request, binding, digest)
        _finish(cur, op)
        cur.execute("SELECT product.commit_sync(%s,%s,%s,%s,%s)",
                    (request["requestId"], digest, request["userId"], binding.taiko_id, Json(result)))
        return cur.fetchone()[0]

    # No network call under either the binding lock or the publication lock.
    # A failed first pull must not even create an empty source.
    try:
        data = wahlap.fetch(binding.taiko_id, token)
    except service.dispatcher.RequestError as exc:
        with runtime.session("score") as cur:
            account_worker.authorize(cur, request)
            return complete(cur, service.failed_result(ids, service.acquisition_error(exc)))
    repo.viewer_owner = request
    with store.exclusive():
        cur = repo.cursor
        _authorize(cur, request, binding, digest)
        repo.require_active_writer()
        if repo.current_digest(cur) != previous:
            return complete(cur, service.failed_result(ids, service.AccountSyncError(
                409, "score_changed", "拉取期间成绩已变化，已保留最新成绩。")))
        save_userdata(binding.taiko_id, data, source="wahlap", publication_store=store)
        return complete(cur, local_outcome(store, ids, targets))


class RequestConflict(Exception):
    pass


@contextmanager
def _acquiring(cursor, kind, request_id, payload):
    op = _claim(kind, request_id, payload)
    yield
    _finish(cursor, op)


def _claim(kind, request_id, payload):
    scope = f"{kind}/{runtime.run_id()}/{request_id}"
    op = str(uuid5(NAMESPACE_URL, scope))
    # The effect fence must survive failure of the source transaction.
    with runtime.session("score") as fence:
        try:
            claimed = events.enqueue(fence, "score", op, scope, 1, "score.acquire", 1, request_id, payload)
        except ValueError:
            raise RequestConflict() from None
        if not claimed or events.claim(fence, "score", op) != (request_id,):
            raise RequestConflict()
    return op


def _finish(cursor, op):
    cursor.execute(
        "UPDATE score.outbox SET status='delivered' WHERE operation_id=%s AND status='unknown'", (op,)
    )
    if cursor.rowcount != 1:
        raise RequestConflict()


def _authorization(actor, request):
    from taiko_bot.runtime.player.center.viewer_source_authority import denied

    grant = request.get("grant")
    developer = actor["kind"] == "developer"
    if not isinstance(grant, dict):
        denied()
    binding = application = None
    provider = "wahlap" if request["scope"] == "wahlap_update" else "hiroba"
    if grant.get("kind") == "owner":
        selected = grant.get("binding")
        if (
            not isinstance(selected, dict)
            or selected.get("taiko_id") != request["source"]
            or selected.get("manual_account_id")
            or selected.get("source") != provider
        ):
            denied()
        binding = str(selected.get("id"))
        if not re.fullmatch("[1-9][0-9]{0,19}", binding):
            denied()
    elif developer and grant.get("kind") == "developer" and set(grant) == {"kind", "applicationId"}:
        application = grant["applicationId"]
        if not isinstance(application, str) or not re.fullmatch("[1-9][0-9]{0,19}", application):
            denied()
    else:
        denied()
    return (
        runtime.run_id(),
        actor["userId"],
        actor["credential"],
        binding,
        request["source"],
        provider,
        actor["tokenId"] if developer else None,
        application,
    )


def mutate_source(request, actor, root, cache_root):
    from taiko_bot.runtime.player.center import source_mutation as source

    if os.getenv("TAIKO_DA2_MODE") in ("production", "acceptance"):
        from taiko_bot.runtime.player.center.viewer_source_authority import proxy_actor, denied
        from .proxy_scores import update, Denied

        grant = request.get("grant")
        account = proxy_actor(actor, grant)
        provider = "wahlap" if request["scope"] == "wahlap_update" else "hiroba"
        if grant["kind"] == "owner":
            binding = grant.get("binding")
            if (not isinstance(binding, dict) or binding.get("source") != provider
                    or binding.get("taiko_id") != request["source"] or binding.get("manual_account_id")
                    or not re.fullmatch("[1-9][0-9]{0,19}", str(binding.get("id")))):
                denied()
            account["bindingId"] = str(binding["id"])
        try:
            return update(account, dict(request, platform=provider), cache_root=cache_root)
        except Denied as exc:
            code = {403: "denied", 409: "hiroba_credentials_missing"}.get(exc.status, "source_unavailable")
            raise source.SourceAuthorityError(exc.status, code) from None
        except RequestConflict:
            raise source.SourceAuthorityError(409, "request_conflict") from None

    # Standalone score contracts run without the production Bot identity.
    params = _authorization(actor, request)
    store = source.AuthorizedPublicationStore(root, request["source"])
    with store.exclusive():
        cursor = store.repository.cursor

        def prove():
            cursor.execute("SELECT score.authorized_source(%s,%s,%s,%s,%s,%s,%s,%s)", params)
            if cursor.fetchone() != (True,):
                raise source.SourceAuthorityError(403, "denied")

        prove()
        store.repository.require_active_writer()
        # The outbox doesn't retain request credentials or user-provided secrets.
        payload = service._json([actor["userId"], *params[3:]]).encode()
        try:
            with _acquiring(cursor, "source-update", request["operationId"], payload):
                return source._acquire(store, request, prove, cursor, cache_root)
        except RequestConflict:
            raise source.SourceAuthorityError(409, "request_conflict") from None
