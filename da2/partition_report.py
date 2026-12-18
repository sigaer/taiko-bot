"""Count/byte and digest pairs, random per-report handles, no reversible join key."""

import csv
from hashlib import sha256
import hmac
import os
import secrets
from .db import laboratory, transaction


def write(conn, run, path):
    secret = secrets.token_bytes(32)
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """WITH sizes AS (
        SELECT partition_key,sum(byte_size) AS bytes FROM score.material JOIN score.raw_record
         USING(run_id,partition_key,source_id,digest) WHERE run_id=%s GROUP BY partition_key
        UNION ALL SELECT partition_key,sum(octet_length(original_bytes)) FROM score.deleted_file
         WHERE run_id=%s GROUP BY partition_key
        ), flags AS (
         SELECT partition_key,string_agg(DISTINCT issue,'|' ORDER BY issue) AS reasons
          FROM score.difference WHERE run_id=%s GROUP BY partition_key
        )
        SELECT partition_key,status,expected_count,imported_count,expected_hash,actual_hash,coalesce(bytes,0),difference_count,reasons
         FROM score.partition LEFT JOIN sizes USING(partition_key) LEFT JOIN flags USING(partition_key)
         WHERE run_id=%s AND (partition_key LIKE 'score/%%' OR partition_key LIKE 'deleted/%%')""",
            (run,) * 4,
        )
        rows = []
        for key, *values in cur:
            handle = hmac.new(secret, key.encode(), sha256).hexdigest()
            rows.append((key.split("/")[0], handle, *values))
    if not rows:
        raise ValueError("empty report")
    with open(
        path, "x", encoding="utf-8", newline="", opener=lambda name, flags: os.open(name, flags, 0o600)
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "group",
                "one_time_handle",
                "status",
                "expected_count",
                "imported_count",
                "expected_hash",
                "actual_hash",
                "logical_bytes",
                "difference_count",
                "reasons",
            )
        )
        writer.writerows(sorted(rows))
    return len(rows)


if __name__ == "__main__":
    import sys

    with laboratory() as c:
        print(write(c, sys.argv[1], sys.argv[2]))
