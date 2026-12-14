"""Read-only file import into a separate private offline PostgreSQL instance.

The parent process only receives counts. Workers open independent connections,
and each source is an atomic checkpoint, including original objects and gaps.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import os
from pathlib import Path
import sys

from .db import laboratory
from .engine import Engine
from .snapshot import Snapshot, deleted, inventory, sources
from .score_repo import import_deleted, import_source


def engine(conn, watermark):
    return Engine(conn, "score", "offline-publication", watermark, "payload-v2")


def initialize(root, watermark):
    global _root, _conn, _engine
    _root = root
    _conn = laboratory()
    _engine = engine(_conn.__enter__(), watermark)


def submit(sid):
    key = "score/" + sha256(sid.encode()).hexdigest()
    try:
        snap = Snapshot(_root, sid)
        stats = Counter({import_source(_engine, snap): 1})
        stats["commits"] = len(snap.commits)
        stats["files"] = len(snap.files)
        stats["bytes"] = sum(len(f.raw) for f in snap.files.values())
        return stats
    except Exception as exc:
        issue = "blocked_" + type(exc).__name__
        _engine.block(key, issue)
        return Counter({issue: 1})


def signature(root, sid):
    entries = inventory(root, sid)
    h = sha256()
    size = 0
    for k, (p, ino, mt, ct) in sorted(entries.items()):
        n = p.stat().st_size
        h.update(repr((k, ino, mt, ct, n)).encode())
        size += n
    return size, h.digest()


def ingest(root, watermark, workers):
    if os.environ["DA2_TEST_DB"] != "da2_offline_test":
        raise ValueError("requires dedicated offline instance")
    with laboratory() as c:
        with c, c.cursor() as cur:
            cur.execute("select auth_method from pg_hba_file_rules where type='local'")
            if cur.fetchall() != [("peer",)]:
                raise ValueError("private peer socket required")
        from .db import install, SQL

        install(c, "score", SQL / "score.sql")
        e = engine(c, watermark)
        print("run", e.run, flush=True)
        stats = Counter()
        bundles = {}
        for name, files in deleted(root):
            bundles[name] = {k: (f.digest, f.mtime, f.ctime) for k, f in files.items()}
            status = import_deleted(e, name, files)
            stats["deleted_" + status] += 1
            stats["deleted_files"] += len(files)
            stats["deleted_bytes"] += sum(len(f.raw) for f in files.values())
        print("deletion inventory", dict(stats), flush=True)
    keys = sources(root)
    first = {sid: signature(root, sid) for sid in keys}
    print("inventory", len(first), sum(size for size, _ in first.values()), flush=True)
    with ProcessPoolExecutor(workers, initializer=initialize, initargs=(root, watermark)) as executor:
        jobs = [executor.submit(submit, sid) for sid in sorted(keys, key=first.get, reverse=True)]
        for i, future in enumerate(as_completed(jobs), 1):
            stats.update(future.result())
            if i % 100 == 0 or i == len(keys):
                print(i, dict(stats), flush=True)
    with laboratory() as c:
        e = engine(c, watermark)
        after = {
            name: {k: (f.digest, f.mtime, f.ctime) for k, f in files.items()} for name, files in deleted(root)
        }
        for name in bundles.keys() | after.keys():
            if after.get(name) != bundles.get(name):
                e.block("deleted/" + sha256(name.encode()).hexdigest(), "watermark_drift")
                stats["drift"] += 1
        for sid in set(sources(root)) | set(keys):
            if first.get(sid) != signature(root, sid):
                e.block("score/" + sha256(sid.encode()).hexdigest(), "watermark_drift")
                stats["drift"] += 1
    print("done", dict(stats), flush=True)
    return (
        2 if any(k.startswith("blocked") or k in ("failed", "deleted_failed", "drift") for k in stats) else 0
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("watermark")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    sys.exit(ingest(args.root, args.watermark, args.workers))
