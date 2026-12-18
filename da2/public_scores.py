"""A bearer grants access to exactly one current, non-manual score source."""
import json
import pwd
import socket
import struct

from . import runtime

SOCKET = "/run/taiko-da2-public-score.sock"


def begin(repo):
    from taiko_bot.runtime.player.center import public_score_token as tokens

    token_hash, expected = repo.public_token
    if repo.identity != expected["taiko_id"]:
        raise tokens.PublicScoreTokenError(401, "invalid_token", "成绩查询 token 无效。")

    def prove():
        tokens._require_token_binding(repo.cursor, token_hash, expected)

    prove()
    repo.store.authorize = prove
    repo._check_access(True)
    repo.cursor.execute("SELECT score.admit_public(%s,%s)", (token_hash, repo.identity))
    repo.activate(repo.cursor.fetchone()[0])


def provider(identity, previous):
    from . import hiroba
    from taiko_bot.runtime.player.center.public_score_token import _resolve_local_userdata_source

    source = _resolve_local_userdata_source(previous)
    if source != "wahlap":
        actor = hiroba.owner(identity)
        if actor:
            with runtime.session("principal", readonly=True) as cur:
                envelope = hiroba._envelope(cur, actor, identity)
            creds = hiroba._decode(identity, envelope)
            if creds:
                return "hiroba", creds
    return source or "wahlap", None


def request(token):
    from taiko_bot.runtime.player.center import public_score_token as tokens

    normalized = tokens._normalize_bearer_token(token)
    try:
        # Reject unknown tokens before starting the privileged acquisition process.
        with runtime.session("score", readonly=True) as cur:
            tokens._resolve_token_binding(cur, tokens._hash_token(normalized))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(180)
            conn.connect(SOCKET)
            conn.sendall(normalized.encode("ascii"))
            conn.shutdown(socket.SHUT_WR)
            with conn.makefile("rb") as stream:
                response = json.load(stream)
        if response.get("ok") is True:
            return response
        raise tokens.PublicScoreTokenError(response["status"], response["error"], response["message"])
    except tokens.PublicScoreTokenError:
        raise
    except Exception:
        raise tokens.PublicScoreTokenError(503, "score_unavailable", "成绩服务暂时不可用，请稍后重试。") from None


def serve(conn):
    from taiko_bot.runtime.player.center import public_score_token as tokens

    _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != pwd.getpwnam("taiko-worker").pw_uid:
        return
    conn.settimeout(5)
    try:
        with conn.makefile("rb") as stream:
            raw = stream.read(49)
        if len(raw) != 48:
            return
        result = tokens.fetch_latest_userdata_by_token(raw.decode("ascii"))
    except tokens.PublicScoreTokenError as exc:
        result = dict(status=exc.status_code, error=exc.error, message=exc.message)
    conn.sendall(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        serve(connection)
