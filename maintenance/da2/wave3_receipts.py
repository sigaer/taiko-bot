"""Check the exact pre-DA2 receipt spelling against the independently sealed log."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
from wave3 import require


def run(conn, apply):
    import collect
    from da2_identity.delta import scan

    with Path("/root/da2-window-20261214/cut-6.jsonl").open() as file:
        marks = json.loads(file.readline())["MySQL"]["domains"]["Product"]["tables"]
    with collect.connect("viewer") as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        for t in ("web_data_sync_logs", "web_data_sync_receipts"):
            scan(cur, t, marks[t])
        cur.execute("""SELECT l.id, r.log_hash,l.status,l.target_ids_json,l.result_json,l.original_bytes,l.compressed_bytes
             FROM taiko.web_data_sync_receipts r JOIN taiko.web_data_sync_logs l
             ON (r.log_id,r.user_id,r.taiko_id)=(l.id,l.user_id,l.taiko_id) ORDER BY l.id""")
        rows = cur.fetchall()
        db.rollback()
    require(len(rows) == 403)
    patterns = Counter()
    for key, proof, *values in rows:
        payload = dict(
            zip(("status", "targetIdsJson", "resultsJson", "originalBytes", "compressedBytes"), values)
        )

        def encode(x):
            return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

        require(sha256(encode(payload).encode()).hexdigest() == proof)
        result = json.loads(values[2])
        patterns[
            (tuple(result[0].keys()), encode(result) == values[2], encode(json.loads(values[1])) == values[1])
        ] += 1
    names = (
        "targetId",
        "label",
        "ok",
        "statusCode",
        "message",
        "receivedBytes",
        "decompressedBytes",
        "songCount",
    )
    require(patterns == {(names, True, True): 403})
    print("verified legacy", len(rows), "canonical result fields", len(names))
