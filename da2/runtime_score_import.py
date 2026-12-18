"""Explicit one-way promotion of one verified score partition to a separate QA run."""

import argparse
import re
from hashlib import sha256
from uuid import UUID

from .db import laboratory, transaction
from .engine import fingerprint
from .score import COLUMNS


def _checksum(cursor, run, key):
    def rows(table):
        with cursor.connection.cursor(name="verify_promoted_score") as stream:
            stream.itersize = 8 if table == "raw_record" else 2048
            stream.execute(f"SELECT * FROM score.{table} WHERE run_id=%s AND partition_key=%s", (run, key))
            for row in stream:
                yield row[2:]

    return fingerprint({table: rows(table) for table in COLUMNS})


def promote(conn, source_run, runtime_run, key):
    """Copy (never move) a sealed partition. Retries never overwrite a later publication."""
    source_run, runtime_run = str(UUID(str(source_run))), str(UUID(str(runtime_run)))
    if source_run == runtime_run or not re.fullmatch("score/[0-9a-f]{64}", key):
        raise ValueError("invalid score promotion")
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SELECT 1 FROM score.current_seal WHERE run_id=%s LIMIT 1", (runtime_run,))
        if cur.fetchone():
            raise ValueError("current-only runs cannot receive publications")
        cur.execute(
            """SELECT p.expected_count,p.expected_hash FROM score.partition p
          JOIN score.migration_run r USING(run_id)
          WHERE p.run_id=%s AND p.partition_key=%s AND r.source_system<>'runtime'
          AND p.status='verified' AND p.difference_count=0 AND p.expected_count>0
          AND p.actual_hash=p.expected_hash AND p.expected_count=p.imported_count
          AND NOT EXISTS(SELECT FROM score.difference d WHERE d.run_id=p.run_id AND d.partition_key=p.partition_key)
          AND EXISTS(SELECT FROM score.migration_run t WHERE t.run_id=%s AND t.source_system='runtime')
          FOR UPDATE OF p""",
            (source_run, key, runtime_run),
        )
        expected = cur.fetchone()
        if not expected:
            raise ValueError("verified input and activated output required")
        cur.execute(
            """SELECT source_id FROM score.source s WHERE run_id=%s AND partition_key=%s
          AND kind='managed' AND EXISTS(SELECT FROM score.head h WHERE
          (h.run_id,h.partition_key,h.source_id)=(s.run_id,s.partition_key,s.source_id))""",
            (source_run, key),
        )
        rows = cur.fetchall()
        if len(rows) != 1 or key != "score/" + sha256(rows[0][0].encode()).hexdigest():
            raise ValueError("missing managed score head")
        identity = rows[0][0]
        cur.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"score/{runtime_run}/{identity}",)
        )
        cur.execute(
            """SELECT p.status,receipt.source_run,receipt.original_hash FROM score.partition p
            LEFT JOIN score.promotion receipt USING(run_id,partition_key)
            WHERE p.run_id=%s AND p.partition_key=%s FOR UPDATE OF p""",
            (runtime_run, key),
        )
        prior = cur.fetchone()
        if prior:
            if prior != ("verified", source_run, expected[1]):
                raise ValueError("runtime source already claimed")
            return False
        cur.execute(
            """INSERT INTO score.partition(run_id,partition_key,expected_count,expected_hash,status)
            VALUES (%s,%s,%s,%s,'loading')""",
            (runtime_run, key, *expected),
        )
        for table, fields in COLUMNS.items():
            columns = ",".join(fields)
            cur.execute(
                f"""INSERT INTO score.{table}(run_id,partition_key,{columns})
               SELECT %s,partition_key,{columns} FROM score.{table}
               WHERE run_id=%s AND partition_key=%s""",
                (runtime_run, source_run, key),
            )
        actual = _checksum(cur, runtime_run, key)
        if actual != expected:
            raise ValueError("promotion verification failed")
        cur.execute(
            """UPDATE score.partition SET imported_count=%s,actual_hash=%s,status='verified',updated_at=now()
            WHERE run_id=%s AND partition_key=%s""",
            (*actual, runtime_run, key),
        )
        cur.execute(
            """INSERT INTO score.promotion(run_id,partition_key,source_run,original_hash)
            VALUES(%s,%s,%s,%s)""",
            (runtime_run, key, source_run, actual[1]),
        )
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--runtime-run", required=True)
    parser.add_argument("--key", required=True)
    args = parser.parse_args()
    with laboratory() as conn:
        changed = promote(conn, args.source_run, args.runtime_run, args.key)
    print("promoted" if changed else "already promoted")


if __name__ == "__main__":
    main()
