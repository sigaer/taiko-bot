"""User-initiated native synchronisation with PG-backed credentials and leases."""
import base64
import json
import os
from pathlib import Path
import time

from . import runtime


def enabled():
    return (os.getenv("TAIKO_WAHLAP_USER_SYNC") == "1" and os.getenv("TAIKO_MESSAGE_MODE") == "live"
            and os.getenv("TAIKO_DA2_MODE") == "production" and os.getenv("TAIKO_DA2_SERVICE") == "bot"
            and "TAIKO_DA2_WRITE_TRIAL" not in os.environ)


class UpstreamError(RuntimeError):
    pass


def cipher():
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM((Path(os.environ["CREDENTIALS_DIRECTORY"]) / "taiko-wahlap").read_bytes())


def metadata(token):
    header, body, signature = token.split(".")
    info = json.loads(base64.urlsafe_b64decode(header + "==="))
    claims = json.loads(base64.urlsafe_b64decode(body + "==="))
    if (info.get("alg") != "HS256" or info.get("typ") != "JWT" or not signature
            or type(claims.get("id")) is not int or claims["id"] <= 0 or type(claims.get("exp")) is not int):
        raise ValueError("invalid login")
    return claims["id"], claims["exp"]


def latest(cur):
    cur.execute("""SELECT envelope FROM score.wahlap_credential WHERE run_id=%s
                   ORDER BY version DESC LIMIT 1""", (runtime.run_id(),))
    blob = bytes(cur.fetchone()[0])
    return cipher().decrypt(blob[:12], blob[12:], runtime.run_id().encode()).decode("ascii")


def active_login(cur):
    token = latest(cur)
    if not token or metadata(token)[1] <= time.time():
        raise UpstreamError("Wahlap 登录凭据已过期，请等待管理员更新后重试。")
    return token


def fetch_for_bot(identity):
    if not enabled():
        raise UpstreamError("Wahlap 上游同步暂未开放，本次未更新。")
    with runtime.session("score", readonly=True) as cur:
        token = active_login(cur)
    return fetch(identity, token)


def fetch(identity, token):
    from taiko_bot.runtime.player.center.update_user import fetch_userdata
    from taiko_bot.services.sync_dispatch_server import RequestError
    try:
        if token:
            data = fetch_userdata(identity, token)
            if isinstance(data, dict):
                return data
            if data == 404:
                raise RequestError("wahlap_user_not_found", 404)
    except RequestError:
        raise
    except Exception:
        pass
    raise RequestError("wahlap_sync_failed", 502)


def authorization(store, identity):
    if (os.getenv("TAIKO_VIEWER_ACCOUNT_WORKER") == "1" and store is not None
            and str(identity) == store.identity and store.repository.viewer_owner):
        store.authorize()
        return active_login(store.repository.cursor)
    proxy = store is not None and getattr(store.repository, "proxy_actor", None)
    if (not enabled() or store is None or str(identity) != store.identity
            or not (store.repository.wahlap_actor or (proxy and proxy[1] == "wahlap")
                    or getattr(store.repository, "public_token", None))):
        raise UpstreamError("Wahlap 上游同步暂未开放，本次未更新。")
    store.authorize()
    return active_login(store.repository.cursor)


def ranking_authorization():
    """Public song ranking requests only. No player score lease or sync."""
    if not enabled():
        return None
    with runtime.session("score", readonly=True) as cur:
        token = latest(cur)
    return token if metadata(token)[1] > time.time() else None


def reserve(identity, seconds):
    with runtime.session("score") as cur:
        cur.execute("""INSERT INTO score.wahlap_slot(run_id,source_id) VALUES (%s,%s)
           ON CONFLICT(run_id,source_id) DO UPDATE SET acquired_at=clock_timestamp()
           WHERE score.wahlap_slot.acquired_at <= clock_timestamp()-make_interval(secs=>%s)""",
                    (runtime.run_id(), identity, seconds))
        return cur.rowcount == 1


def begin(repo):
    """Inside the EX transaction. Any upstream or validation error rolls back origin creation."""
    from .runtime_score_binding import authorize_native
    authorize_native(repo.store, repo.wahlap_actor)
    repo._check_access(True)
    repo.cursor.execute("SELECT score.admit_wahlap(%s,%s)", (repo.wahlap_actor, repo.identity))
    kind, = repo.cursor.fetchone()
    repo.activate(kind)
