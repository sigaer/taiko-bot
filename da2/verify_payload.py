"""Stream original and normalized PostgreSQL evidence, verify every observation, then replay."""

from collections import Counter, defaultdict
from hashlib import sha256
from itertools import groupby, zip_longest
import os
import time

import orjson
from taiko_bot.history_adapter import iter_trend_history
from .db import laboratory, transaction
from .replay import history_order, apply
from .score import restore_document


def groups(conn, table, order, params):
    with conn.cursor(name="check_" + table) as cur:
        cur.itersize = 1024
        cur.execute(
            f"""SELECT * FROM score.{table}
                       WHERE run_id=%s AND partition_key=%s ORDER BY digest,{order}""",
            params,
        )
        for digest, rows in groupby(cur, key=lambda row: row[3]):
            yield digest, [row[2:] for row in rows]


def checked_documents(conn, params, stats, expected):
    decoded = {}
    charts = groups(conn, "chart_score", "ordinal", params)
    fields = groups(conn, "field_value", "path", params)
    chart = next(charts, None)
    field = next(fields, None)
    with conn.cursor(name="check_bytes") as cur:
        cur.itersize = 12
        cur.execute(
            """SELECT digest,byte_size,original_bytes FROM score.raw_record
                       WHERE run_id=%s AND partition_key=%s ORDER BY digest""",
            params,
        )
        for digest, n, raw in cur:
            if len(raw) != n or sha256(raw).hexdigest() != digest:
                raise ValueError("raw_digest")
            stats["raw_bytes"] += n
            stats["raw_objects"] += 1
            if digest not in expected:
                continue
            if not field or field[0] != digest:
                raise ValueError("unmapped_document")
            typed = chart[1] if chart and chart[0] == digest else []
            doc = restore_document(typed, field[1])
            original = orjson.loads(raw)
            if doc != original or orjson.dumps(doc, option=orjson.OPT_SORT_KEYS) != orjson.dumps(
                original, option=orjson.OPT_SORT_KEYS
            ):
                raise ValueError("structured_roundtrip")
            # After equality (including numeric types), retain only the SQL representation.
            decoded[digest] = doc
            stats["typed_documents"] += 1
            stats["chart_rows"] += len(typed)
            if typed:
                chart = next(charts, None)
            field = next(fields, None)
    if chart or field or decoded.keys() != expected:
        raise ValueError("observation_coverage")
    return decoded


def verify(cur, run, key):
    params = (run, key)
    stats = Counter()
    cur.execute("SELECT commit_id FROM score.head WHERE run_id=%s AND partition_key=%s", params)
    head = (cur.fetchone() or ("legacy",))[0]
    cur.execute(
        """SELECT revision,ordinal,logical_name,digest,mtime_ns FROM score.observation
                 WHERE run_id=%s AND partition_key=%s ORDER BY revision,ordinal""",
        params,
    )
    seen = set()
    revisions = defaultdict(list)
    for cid, ordinal, name, digest, ns in cur:
        seen.add(digest)
        if ordinal:
            if ordinal != len(revisions[cid]) + 1:
                raise ValueError("ordinal_gap")
            revisions[cid].append((name, digest, ns))
        elif cid == head:
            stats["current"] += 1
    decoded = checked_documents(cur.connection, params, stats, seen)
    for cid, items in revisions.items():
        raw_items = [
            dict(historyFormat="raw-v1", fileName=k[8:], fileMtime=ns / 1e9, payload=decoded[h])
            for k, h, ns in items
        ]
        events = [(history_order(k, ns), decoded[h]) for k, h, ns in items]
        if [k for k, d in events] != sorted(k for k, d in events):
            raise ValueError("ordering")
        sql_states = apply(((stamp, d) for (stamp, k), d in events), stats)
        for old, sql in zip_longest(iter_trend_history(raw_items), sql_states):
            if old != sql:
                raise ValueError("state_mismatch")
            stats["history" if cid == head else "older"] += 1
    stats["sources"] += 1
    return stats


def check(run, expected_count=None, *, idle_timeout=900):
    last_progress = time.monotonic()
    done = set()
    counts = Counter()
    with laboratory() as conn:
        while True:
            with transaction(conn, "score", "loader") as cur:
                cur.execute(
                    """SELECT partition_key FROM score.partition WHERE run_id=%s
                        AND partition_key LIKE 'score/%%' AND status IN ('verified','quarantined')
                        AND actual_hash=expected_hash AND imported_count=expected_count ORDER BY updated_at""",
                    (run,),
                )
                keys = [key for (key,) in cur]
                cur.execute(
                    """SELECT count(*) FROM score.partition WHERE run_id=%s AND partition_key LIKE 'score/%%'
                    AND (status='failed' OR (status='quarantined' AND
                    (actual_hash IS DISTINCT FROM expected_hash OR imported_count<>expected_count)))""",
                    (run,),
                )
                if cur.fetchone()[0]:
                    raise ValueError("unreadable source partitions")
                if expected_count is not None and len(keys) > expected_count:
                    raise ValueError("unexpected partition count")
            for key in keys:
                if key in done:
                    continue
                try:
                    with transaction(conn, "score", "loader") as cur:
                        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                        counts.update(verify(cur, run, key))
                except Exception as exc:
                    reason = (
                        str(exc)
                        if type(exc) is ValueError and str(exc).isidentifier()
                        else type(exc).__name__
                    )
                    counts["blocked_" + reason] += 1
                done.add(key)
                last_progress = time.monotonic()
                if len(done) % 100 == 0 or len(done) < 4:
                    print(len(done), dict(counts), flush=True)
            if expected_count is None or len(done) >= expected_count:
                break
            if time.monotonic() - last_progress >= idle_timeout:
                raise TimeoutError("incomplete score import")
            time.sleep(3)
        print("checked", dict(counts), flush=True)
        if not done or any(k.startswith("blocked_") for k in counts):
            raise ValueError("unverified partitions")
    return counts


if __name__ == "__main__":
    import sys

    if os.environ.get("TZ") != "Asia/Shanghai":
        raise ValueError("expected Asia/Shanghai")
    time.tzset()
    check(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None)
