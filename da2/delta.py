"""Capture only the sources that moved during a prior offline watermark."""

from pathlib import Path
from hashlib import sha256
from collections import Counter
from .db import laboratory, transaction
from .payload import engine, signature
from .score_repo import import_source
from .snapshot import Snapshot
from .verify_payload import verify


def capture(conn, root, prior, watermark):
    with transaction(conn, "score", "loader") as cur:
        cur.execute(
            """SELECT s.source_id,partition_key FROM score.source s JOIN score.difference USING(run_id,partition_key)
            WHERE issue='watermark_drift' AND run_id=%s""",
            (prior,),
        )
        changed = cur.fetchall()
    if not changed:
        raise ValueError("no materialized drifted sources")
    e = engine(conn, watermark)
    if e.run == prior:
        raise ValueError("new watermark required")
    totals = Counter()
    for sid, key in changed:
        before = signature(root, sid)
        snap = Snapshot(root, sid)
        if key != "score/" + sha256(sid.encode()).hexdigest():
            raise ValueError("partition mismatch")
        status = import_source(e, snap)
        if signature(root, sid) != before:
            e.block(key, "watermark_drift")
            raise ValueError("second watermark moved")
        if status not in ("verified", "quarantined"):
            raise ValueError("delta did not load")
        with transaction(conn, "score", "loader") as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            totals.update(verify(cur, e.run, key))
        totals[status] += 1
        totals["files"] += len(snap.files)
        totals["bytes"] += before[0]
    return e.run, dict(totals)


if __name__ == "__main__":
    import sys
    import os

    if os.environ.get("TZ") != "Asia/Shanghai" or os.environ["DA2_TEST_DB"] != "da2_offline_test":
        raise ValueError("requires offline Shanghai instance")
    with laboratory() as c:
        print(*capture(c, Path(sys.argv[1]), sys.argv[2], sys.argv[3]))
