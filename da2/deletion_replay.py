"""Replay archived evidence per bundle without restoring a deleted source."""

from collections import Counter, defaultdict
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
import orjson
from .db import laboratory, transaction
from .replay import history_order, apply
from taiko_bot.history_adapter import iter_trend_history


def inspect_bundle(rows):
    stats = Counter()
    history = []
    for name, digest, raw, mtime in rows:
        if sha256(raw).hexdigest() != digest:
            raise ValueError("archived bytes changed")
        path = Path(name)
        if len(path.parts) == 1 and path.name.endswith("data.json"):
            if not isinstance(orjson.loads(raw), dict):
                raise ValueError("unsupported current")
            stats["current"] += 1
        elif len(path.parts) == 2 and path.name.startswith("data_") and path.suffix == ".json":
            doc = orjson.loads(raw)
            history.append((history_order(path.name, mtime), mtime, doc))
        else:
            stats["auxiliary"] += 1
    if stats["current"] != 1:
        raise ValueError("missing or ambiguous deleted current")
    history.sort(key=lambda x: x[0])
    items = [
        dict(historyFormat="raw-v1", fileName=name, fileMtime=ns / 1e9, payload=doc)
        for (_, name), ns, doc in history
    ]
    events = [(stamp, doc) for (stamp, _), _, doc in history]
    stats["history"] = len(history)
    for expected, actual in zip_longest(iter_trend_history(items), apply(events, stats)):
        if expected != actual:
            raise ValueError("archived replay")
        stats["steps"] += 1
    stats["bundles"] += 1
    return stats


def replay(conn, run):
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """SELECT d.partition_key,d.kind FROM score.deleted_bundle d JOIN score.partition p USING(run_id,partition_key)
          WHERE run_id=%s AND p.status='quarantined' AND p.expected_hash=p.actual_hash
          AND p.expected_count=p.imported_count""",
            (run,),
        )
        groups = cur.fetchall()
        totals = defaultdict(Counter)
        for key, kind in groups:
            cur.execute(
                """SELECT logical_name,digest,original_bytes,mtime_ns FROM score.deleted_file
                WHERE run_id=%s AND partition_key=%s""",
                (run, key),
            )
            try:
                totals[kind].update(inspect_bundle(cur))
            except (ValueError, TypeError, KeyError, AttributeError):
                totals[kind]["unsupported"] += 1
    return {k: dict(v) for k, v in totals.items()}


if __name__ == "__main__":
    import os
    import sys
    import json

    if os.environ.get("TZ") != "Asia/Shanghai":
        raise ValueError("Shanghai timezone required")
    with laboratory() as conn:
        stats = replay(conn, sys.argv[1])
        print(json.dumps(stats, sort_keys=True))
        if not stats or any(v.get("unsupported") for v in stats.values()):
            sys.exit(2)
