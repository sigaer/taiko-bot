"""A read-only systemd lease for the two fixed Makina callers."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import socket
import struct
import sys

PUBLIC = tuple(json.loads(Path(__file__).with_name("public.json").read_text()))
CHART = ("song_data.json", "song_alias.json", "song_id2tjapath.json")
PEERS = {"/run/taiko-da2-makina-catalog.sock": "root", "/run/taiko-da2-makina-knowledge.sock": "openclaw"}


def request(peer, command):
    if peer == "root" and command in ("stamp", "chart"):
        return CHART, command == "chart"
    if peer == "openclaw":
        if command in ("list", "search"):
            return PUBLIC, command == "search"
        if command in PUBLIC:
            return (command,), True
    raise ValueError("Unsupported public request")


_songs = None  # (run, revision), digest, size


def songs(cur, run, bodies):
    """Render the song document only for a new release or a caller of its bytes.

    The adapter asks for a stamp every second. Every writer of the song tables
    also replaces the release revision, which this transaction's snapshot reads.
    """
    global _songs
    from da2.slim import catalog as slim_catalog

    cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run,))
    row = cur.fetchone()
    if not row:
        raise ValueError("Public catalog unavailable")
    key = run, row[0]
    if not bodies and _songs is not None and _songs[0] == key:
        return "song_data.json", *_songs[1:]
    merged, _raw = slim_catalog.catalogue_rows(cur)
    body = json.dumps(merged, ensure_ascii=False, separators=(",", ":")).encode()
    _songs = key, hashlib.sha256(body).hexdigest(), len(body)
    return ("song_data.json", *_songs[1:]) + ((body,) if bodies else ())


def snapshot(cur, run, names, bodies):
    column = ",original_bytes" if bodies else ""
    regular = [name for name in names if name != "song_data.json"]
    cur.execute(f"""SELECT name,digest,byte_size{column} FROM da2_catalog.shared_dataset
                     WHERE name=ANY(%s::text[])""", (regular,))
    rows = {row[0]: row for row in cur}
    if "song_data.json" in names:
        rows["song_data.json"] = songs(cur, run, bodies)
    if set(rows) != set(names) or any(not 0 < row[2] <= 16 << 20 for row in rows.values()):
        raise ValueError("Public catalog unavailable")
    return [rows[name] for name in names]


def serve(stream, output, peer):
    from da2.runtime import run_id, session
    for line in iter(lambda: stream.readline(128), b""):
        if not line.endswith(b"\n"):
            raise ValueError("Invalid request")
        names, bodies = request(peer, line[:-1].decode("ascii"))
        with session("catalog", readonly=True) as cur:
            rows = snapshot(cur, run_id(), names, bodies)
        # Metadata and bytes are from one REPEATABLE READ snapshot. No DB
        # transaction remains open while a caller consumes the response.
        output.write(json.dumps([row[:3] for row in rows]).encode() + b"\n")
        if bodies:
            for row in rows:
                output.write(row[3])
        output.flush()
        del rows
        if peer == "openclaw":
            return


def main():
    if os.geteuid() != pwd.getpwnam("taiko-worker").pw_uid or os.environ["TAIKO_DA2_SERVICE"] != "worker":
        raise SystemExit("Worker identity required")
    with socket.socket(fileno=os.dup(0)) as sock:
        name = PEERS[sock.getsockname()]
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != pwd.getpwnam(name).pw_uid:
            raise SystemExit("Invalid caller")
    base = Path("/opt/taiko-da2/runtime")
    sys.path[:0] = [str(base / folder) for folder in ("bot", "lib", "ops")]
    from legacy_guard import guard
    sys.addaudithook(guard)
    serve(sys.stdin.buffer, sys.stdout.buffer, name)


if __name__ == "__main__":
    main()
