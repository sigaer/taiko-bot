"""Bind mutations are Principal-owned. Score reads the exact current selection by contract."""

import re
from datetime import datetime, timezone

from . import runtime


def _lock(cursor, principal):
    cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"principal/{runtime.run_id()}/{principal}",)
    )


def mutate(principal, action, value, source, force_last):
    from taiko_bot.runtime.player.center import bot_binding_mutation as bindings

    with runtime.session("principal") as cursor:
        _lock(cursor, principal)
        rows, virtual = bindings._read(cursor, principal)
        return bindings._apply(
            cursor, principal, rows, virtual, action, value, source, force_last, postgres=True
        )


def selection(principal):
    from taiko_bot.runtime.player.center.bot_binding_mutation import _read

    with runtime.session("principal", readonly=True) as cursor:
        return _read(cursor, principal, locked=False)


def metadata(keys):
    with runtime.session("principal", readonly=True) as cursor:
        cursor.execute(
            """SELECT b.qq,b.id,b.slot_index,b.is_current,b.source,COALESCE(s.current_virtual,0)
            FROM principal.bind b LEFT JOIN principal.taiko_bind_identity_state s
            ON b.qq=s.identity_key AND b.run_id=s.run_id
            WHERE b.qq=ANY(%s) ORDER BY b.qq,b.slot_index,b.row_id LIMIT %s""",
            (keys, 128 * len(keys) + 1),
        )
        return cursor.fetchall()


def manage(identity, principal, action, *, authorize=None):
    from taiko_bot.runtime.player.center import score_token_authority as auth

    tokens = auth.tokens
    # Token management serializes against score writes but never creates a
    # journal. A valid imported current-only source may not have a head yet.
    with runtime.session("score") as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                       (f"score/{runtime.run_id()}/{identity}",))
        _lock(cursor, principal)
        selected = auth.read_bot_current_binding(cursor, principal, score_contract=True, proxy=authorize is not None)
        auth._external(selected, identity)
        if authorize is not None:
            authorize(cursor, selected)
        if action == "status":
            return auth._status(cursor, identity)[0]
        if action == "revoke":
            cursor.execute("DELETE FROM score.public_score_tokens WHERE taiko_id=%s", (identity,))
            return {"taiko_id": identity, "revoked": cursor.rowcount > 0}
        if action != "issue":
            raise auth._denied()
        cursor.execute("""SELECT EXISTS(SELECT FROM da2_slim.score_source s
            WHERE s.id=%s AND NOT coalesce((s.extra->>'current_present')::boolean,true)
              AND (coalesce((s.extra->>'deleted')::boolean,false)
                   OR coalesce((s.extra->>'excluded')::boolean,false)))""", (identity,))
        if cursor.fetchone()[0]:
            raise auth._unavailable()
        token = tokens.generate_public_score_token()
        if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{48}", token):
            raise auth._unavailable()
        mask = tokens.mask_public_score_token(token)
        cursor.execute(
            """INSERT INTO score.public_score_tokens
              (run_id,partition_key,id,taiko_id,token_hash,token_mask,created_at,updated_at)
            VALUES (%s,'runtime',nextval('score.public_token_id_seq'),%s,%s,%s,now(),now())
            ON CONFLICT(run_id,taiko_id) DO UPDATE SET token_hash=EXCLUDED.token_hash,
              token_mask=EXCLUDED.token_mask,last_used_at=NULL,updated_at=now()""",
            (runtime.run_id(), identity, tokens._hash_token(token), mask),
        )
        return {
            "taiko_id": identity,
            "owner_identity": principal,
            "owner_display": auth.format_identity_for_display(principal),
            "token": token,
            "token_mask": mask,
        }


def fetch(token_hash):
    from taiko_bot.runtime.player.center import public_score_token as tokens

    with runtime.session("score", readonly=True) as cursor:
        expected = tokens._resolve_token_binding(cursor, token_hash)
    identity = expected["taiko_id"]
    from taiko_bot.runtime.player.center.source_mutation import AuthorizedPublicationStore
    from . import wahlap, hiroba
    from .public_scores import provider

    store = AuthorizedPublicationStore(tokens._userdata_root(), identity)
    store.repository.public_token = token_hash, expected
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_bot.services.sync_dispatch_server import RequestError
    from .slim import repository

    with runtime.session("score", readonly=True) as cur:
        if tokens._resolve_token_binding(cur, token_hash) != expected:
            raise tokens.PublicScoreTokenError(401, "invalid_token", "成绩查询 token 无效。")
        doc = repository.current_sources(cur, [identity]).get(identity)
    previous = {"_meta": {"source": doc.writer_source}} if doc else None
    source, credentials = provider(identity, previous)
    data = notify = None
    if source == "hiroba":
        if not tokens.peek_hiroba_sync_cooldown(identity):
            try:
                data, notify = hiroba.fetch(identity, credentials)
            except hiroba.IncompleteScores:
                raise tokens.PublicScoreTokenError(
                    502, "update_failed", str(hiroba.IncompleteScores(first=doc is None))
                ) from None
            except Exception:
                if not doc:
                    raise tokens.PublicScoreTokenError(502, "update_failed", "拉取 Hiroba 成绩失败，请稍后重试。") from None
    else:
        try:
            data = wahlap.fetch_for_bot(identity)
        except RequestError as error:
            if error.status == 404:
                raise tokens.PublicScoreTokenError(404, "user_not_found", "鼓众广场未找到该绑定 ID 的玩家成绩。") from None
            raise tokens.PublicScoreTokenError(502, "update_failed", "拉取鼓众成绩失败，请稍后重试。") from None

    with store.exclusive():
        cursor = store.repository.cursor
        tokens._require_token_binding(cursor, token_hash, expected)
        store.repository.require_active_writer()
        if data is not None and store.repository.current_digest(cursor) == (doc.digest if doc else None):
            save_userdata(identity, data, source=source, on_commit=notify, publication_store=store)
        store.authorize()
        payload = tokens._load_local_userdata(identity, publication_store=store)
        cursor.execute(
            """UPDATE score.public_score_tokens SET last_used_at=now(),updated_at=now()
                          WHERE run_id=da2_endpoint.authorized_run() AND id=%s AND token_hash=%s AND taiko_id=%s""",
            (expected["token_row_id"], token_hash, identity),
        )
        if cursor.rowcount != 1:
            raise tokens.PublicScoreTokenError(401, "invalid_token", "成绩查询 token 无效。")
        stamp = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
        return {"ok": True, "taikoId": identity, "fetchedAt": stamp, "data": payload}


def current_wahlap(cursor, principal, identity):
    from taiko_bot.runtime.player.center.bot_binding_authority import BotBindingDenied, read_bot_current_binding
    from taiko_bot.runtime.player.center.native_wahlap_update import NativeWahlapDenied
    try:
        current = read_bot_current_binding(cursor, principal, score_contract=True)
    except BotBindingDenied:
        raise NativeWahlapDenied() from None
    if current.taiko_id != identity or current.source != "wahlap":
        raise NativeWahlapDenied()
    return current


def authorize_native(store, principal):
    from taiko_bot.runtime.player.center.native_wahlap_update import NativeWahlapDenied
    cursor = store.repository.cursor
    _lock(cursor, principal)

    def read():
        return current_wahlap(cursor, principal, store.identity)

    expected = read()
    store.repository.require_active_writer()

    def prove():
        store._require_lock(write=True)
        if read() != expected:
            raise NativeWahlapDenied()

    return prove
