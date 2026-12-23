"""Credential renewal for Miku and authenticated public control requests."""
import logging
import os
import socket
import time

import requests

from da2 import runtime, wahlap


def valid_session(token):
    response = requests.post("https://wl-taiko.wahlap.net/api/user/all/title",
                             headers={"Authorization": "Bearer " + token},
                             json={"page": 1, "pageSize": 1, "unlock": 0},
                             timeout=(4, 9), allow_redirects=False)
    if response.status_code not in (200, 201):
        return False
    payload = response.json()
    return (payload.get("statusCode", 200) in (0, 200) and payload.get("code", 0) in (0, 200)
            and isinstance((payload.get("data") or {}).get("list"), list))


def _notify_titles():
    # Wake the existing socket worker after commit. Never send credentials over
    # this socket or hold up login while the worker contacts Wahlap.
    if os.getenv("TAIKO_DA2_MODE") != "production":
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(0.25)
            conn.connect("/run/taiko-da2-titles.sock")
    except OSError:
        logging.getLogger(__name__).warning("Title refresh notification unavailable")


def renew(token):
    try:
        actor, expires = wahlap.metadata(token)
    except (ValueError, KeyError, AttributeError, TypeError):
        return b"invalid"
    if expires <= time.time():
        return b"invalid"
    with runtime.session("score", readonly=True) as cur:
        previous = wahlap.latest(cur)
    owner, prior = wahlap.metadata(previous)
    if actor != owner or expires < prior:
        return b"invalid"
    if previous == token:
        return b"ok"
    if not valid_session(token):
        return b"invalid"
    with runtime.session("score") as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("login/" + runtime.run_id(),))
        current = wahlap.latest(cur)
        if current == token:
            return b"ok"
        if current != previous:
            return b"retry"
        nonce = os.urandom(12)
        blob = nonce + wahlap.cipher().encrypt(nonce, token.encode("ascii"), runtime.run_id().encode())
        cur.execute("INSERT INTO score.wahlap_credential(run_id,envelope) VALUES (%s,%s)",
                    (runtime.run_id(), blob))
    _notify_titles()
    return b"ok"


def signed_update(authorization, raw):
    """Consume a verified nonce durably before attempting the credential write."""
    from taiko_bot.services.credential_control import ControlError, _prove

    _, revision, client, claims, credential = _prove(authorization, raw, "taiko-token", int(time.time()))
    with runtime.session("score") as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("renew/" + runtime.run_id(),))
        if _prove(authorization, raw, "taiko-token", int(time.time()))[1] != revision:
            raise ControlError(403)
        cur.execute("DELETE FROM score.credential_nonce WHERE run_id=%s AND expires < %s",
                    (runtime.run_id(), int(time.time()) - 120))
        cur.execute("INSERT INTO score.credential_nonce VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (runtime.run_id(), client, claims["jti"], claims["exp"]))
        if cur.rowcount != 1:
            raise ControlError(409)
    result = renew(credential)
    if result != b"ok":
        raise ControlError(403 if result == b"invalid" else 503)
