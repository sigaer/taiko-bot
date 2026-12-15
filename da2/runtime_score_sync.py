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
        store.repository.viewer_owner = request
        store.authorize = lambda: _authorize(store.repository.cursor, request, binding, digest)
    with store.exclusive():
        cursor = store.repository.cursor
        _authorize(cursor, request, binding, digest)
        store.repository.require_active_writer()
        try:
            with _acquiring(cursor, "score-sync", request_id, digest.encode()):
                data, results = service._acquire_and_dispatch(store, ids)
                _authorize(cursor, request, binding, digest)
        except RequestConflict:
            raise service.AccountSyncError(409, "request_conflict", "同步请求已处理或结果待核对。") from None
        success = sum(bool(result["ok"]) for result in results)
        result = {
            "status": "success" if success == len(ids) else "partial" if success else "failed",
            "targetIdsJson": service._json(ids),
            "resultsJson": service._json(results),
            "originalBytes": len(data.raw_buffer),
            "compressedBytes": len(data.compressed_buffer),
        }
        if request.get("credential"):
            from psycopg2.extras import Json
            cursor.execute("SELECT product.commit_sync(%s,%s,%s,%s,%s)",
                           (request_id, digest, request["userId"], binding.taiko_id, Json(result)))
            return cursor.fetchone()[0]
        return result


class RequestConflict(Exception):
    pass


@contextmanager
def _acquiring(cursor, kind, request_id, payload):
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
    yield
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
    if grant.get("kind") == "owner":
        selected = grant.get("binding")
        if (
            not isinstance(selected, dict)
            or selected.get("taiko_id") != request["source"]
            or selected.get("manual_account_id")
            or selected.get("source") != "wahlap"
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
        "wahlap",
        actor["tokenId"] if developer else None,
        application,
    )


def mutate_source(request, actor, root, cache_root):
    from taiko_bot.runtime.player.center import source_mutation as source

    if request["scope"] != "wahlap_update" or request["includeImage"]:
        # Hiroba secrets and the complete dressing/render catalogs are offline.
        raise source.SourceAuthorityError(503, "source_unavailable")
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
