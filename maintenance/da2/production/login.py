"""Root-only Miku socket. Authorize a renewal before appending its encrypted version."""
import os
import socket
import struct
import sys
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
    return b"ok"


def main():
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != 0:
            return
        conn.settimeout(3)
        try:
            data = conn.makefile("rb").read(8193)
            response = renew(data.decode("ascii")) if 0 < len(data) <= 8192 else b"invalid"
        except Exception:
            response = b"retry"
        conn.sendall(response)


if __name__ == "__main__":
    main()
