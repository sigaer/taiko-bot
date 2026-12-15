"""One request from the authenticated local Viewer. Never log credentials or payloads."""
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
import pwd
import re
import secrets
import socket
import struct
import sys
import time

from da2 import runtime, wahlap
from da2.ops.production import settings


def authorize(cur, request, admit=False):
    binding = request["binding"]
    cur.execute("SELECT score.viewer_lease(%s,%s,%s,%s,%s,%s)",
                (request["userId"], int(binding["id"]), binding["taiko_id"], binding["source"],
                 request["credential"], admit))
    return cur.fetchone()[0]


def start_write(repo, request):
    repo._check_access(True)
    baseline = repo.sealed
    if "manual" in request:
        from da2 import manual
        kind = manual.begin(repo, request)
    else:
        kind = authorize(repo.cursor, request, True)
    if kind == "new":
        repo.adopt()
    elif kind == "current_only":
        if not baseline:
            raise ValueError("missing baseline")
        from uuid import uuid4
        repo.sealed = None
        repo.append(dict(schema=1, identity=repo.identity, sequence=0, commitId=uuid4().hex,
                         files={"current": {k: baseline[k] for k in ("sha256", "bytes")}},
                         fileMtimes={"current": baseline["mtime"]}, fileCtimes={"current": baseline["ctime"]}), None)


def lock_charts(repo, charts):
    from psycopg2.extras import execute_values
    request = repo.viewer_owner
    if (not request or request["binding"]["source"] == "manual" or not isinstance(charts, list)
            or not 1 <= len(charts) <= 20000 or any(
                type(song) is not int or song <= 0 or type(level) is not int or not 1 <= level <= 5
                for song, level in charts)):
        raise ValueError("invalid chart lock")
    execute_values(repo.cursor, """INSERT INTO score.web_song_locks
        (run_id,partition_key,id,user_id,taiko_id,song_no,level,is_locked,created_at,updated_at)
        VALUES %s ON CONFLICT(run_id,user_id,taiko_id,song_no,level)
        DO UPDATE SET is_locked=1,updated_at=localtimestamp""",
        [(repo.run, request["userId"], repo.identity, song, level) for song, level in charts],
        template="(%s,'runtime',nextval('score.viewer_lock_seq'),%s,%s,%s,%s,1,localtimestamp,localtimestamp)")


def login():
    with runtime.session("score", readonly=True) as cur:
        cur.execute("SELECT 1 FROM score.wahlap_credential WHERE run_id=%s LIMIT 1", (runtime.run_id(),))
        if not cur.fetchone():
            return None
        value = wahlap.latest(cur)
    return value if wahlap.metadata(value)[1] > time.time() else None


def token(request):
    source = request["binding"]["taiko_id"]
    action = request["action"]
    if request["binding"]["source"] not in ("wahlap", "hiroba") or action not in ("issue", "status", "revoke"):
        raise ValueError("invalid action")
    issued, revoked = None, False
    available = bool(login()) if action == "status" else None
    with runtime.session("score") as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    ("score/" + runtime.run_id() + "/" + source,))
        authorize(cur, request)
        if action == "issue":
            issued = secrets.token_hex(24)
            cur.execute("""INSERT INTO score.public_score_tokens
                (run_id,partition_key,id,taiko_id,token_hash,token_mask,created_at,updated_at)
                VALUES (%s,'runtime',nextval('score.public_token_id_seq'),%s,%s,%s,localtimestamp,localtimestamp)
                ON CONFLICT (run_id,taiko_id) DO UPDATE SET token_hash=excluded.token_hash,
                  token_mask=excluded.token_mask,last_used_at=NULL,updated_at=localtimestamp""",
                (runtime.run_id(), source, sha256(issued.encode()).hexdigest(), issued[:8]+"..."+issued[-8:]))
        elif action == "revoke":
            cur.execute("DELETE FROM score.public_score_tokens WHERE run_id=%s AND taiko_id=%s",
                        (runtime.run_id(), source))
            revoked = cur.rowcount > 0
        cur.execute("""SELECT token_mask,last_used_at,created_at,updated_at FROM score.public_score_tokens
                       WHERE run_id=%s AND taiko_id=%s""", (runtime.run_id(), source))
        row = cur.fetchone()
        status = {"taikoId": source, "exists": bool(row), "tokenMask": row[0] if row else None}
        for index, key in enumerate(("lastUsedAt", "createdAt", "updatedAt"), 1):
            status[key] = row[index].isoformat(timespec="seconds") if row and row[index] else None
    return dict(token=issued, revoked=revoked, status=status, available=available)


def query(action, body):
    import requests
    auth = login()
    if not auth:
        raise wahlap.UpstreamError("鼓众登录已失效，请稍后重试")
    if action == "search":
        keyword = body["keyword"]
        if not isinstance(keyword, str) or not 0 < len(keyword) <= 128:
            raise ValueError("invalid keyword")
        path = "/api/user/search/player"
        payload = {"keyword": keyword, "page": 1, "pageSize": 10}
    else:
        path = body["path"]
        if not re.fullmatch(r"/api/ranking/[0-9]+/[0-9]+(?:/[0-9]+)?", path):
            raise ValueError("invalid ranking")
        payload = None
    result = requests.request("POST" if payload else "GET", "https://wl-taiko.wahlap.net"+path,
        json=payload, headers={"Authorization": auth, "User-Agent": "Mozilla/5.0",
        "Referer": "https://servicewechat.com/wxeafab0667490cd23/21/page-frame.html"},
        timeout=15, allow_redirects=False)
    result.raise_for_status()
    data = result.json()
    if str(data.get("statusCode")) in ("401", "403") or data.get("message") == "Unauthorized":
        raise wahlap.UpstreamError("鼓众登录已失效，请稍后重试")
    return data


def sync(request):
    from taiko_bot.runtime.player.center.account_sync import run_account_sync, AccountSyncError
    try:
        return run_account_sync(request)
    except AccountSyncError as exc:
        # A definite failure ends the reservation. An interrupted connection
        # never generates a result, so an unknown effect cannot be retried.
        results = [dict(targetId=target, label="Sakura bot", ok=False, statusCode=int(exc.status),
                        message=exc.message, receivedBytes=0, decompressedBytes=0, songCount=None)
                   for target in request["targetIds"]]
        return dict(status="failed", targetIdsJson=json.dumps(request["targetIds"]),
                    resultsJson=json.dumps(results, ensure_ascii=False), originalBytes=0, compressedBytes=0)


def main():
    service, run, _, pin = settings()
    if (service != "sync" or os.geteuid() != pwd.getpwnam("taiko-sync").pw_uid
            or not pin or os.environ.get("TAIKO_DA2_INTERNAL_RUN") != run):
        raise ValueError("invalid service")
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != pwd.getpwnam("taiko-viewer").pw_uid or sock.getsockname() != "/run/taiko-da2-account.sock":
            raise ValueError("invalid peer")
    line = sys.stdin.buffer.readline(32769)
    if len(line) > 32768 or not line.endswith(b"\n"):
        raise ValueError("invalid frame")
    request = json.loads(line)
    if request.get("run") != run or request.get("pin") != pin:
        raise ValueError("invalid run")
    action, body = request["action"], request["body"]
    if action == "write":
        from taiko_store.bridge import main as bridge
        sys.argv = ["bridge", "--root", "/tmp/da2/userdata", "--mode", "write",
                    "--identity", body["binding"]["taiko_id"], "--lifetime", str(body["lifetime"])]
        return bridge(viewer_owner=body)
    try:
        with redirect_stdout(io.StringIO()):
            if action in ("ranking", "search"):
                value = query(action, body)
            elif action == "manual":
                from da2 import manual
                value = manual.dispatch(body)
            elif action == "token":
                value = token(body)
            elif action == "sync":
                value = sync(body)
            else:
                raise ValueError("unsupported operation")
        result = dict(ok=True, value=value)
    except Exception as error:
        print("account", action, type(error).__name__, file=sys.stderr)
        result = dict(ok=False, status=503, message="成绩服务暂不可用，请稍后重试")
        if action == "manual":
            from da2 import manual
            result = manual.response(error)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)


if __name__ == "__main__":
    sys.exit(main())
