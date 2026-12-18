"""Project trusted SQL currents to a fresh, read-only QA run. No publication is created."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from uuid import UUID

import orjson

from .db import SQL, install, laboratory, transaction
from .engine import fingerprint
from .runtime import activate, run_id
from .runtime_score_import import _checksum
from .score import COLUMNS
from .score_repo import ScoreRepository
from .verify_current import Excluded, archive_reference, deletion_evidence, inventory, prove


def _projection(cur, scope, proof):
    """Match only this source's exact current observation and its typed rows."""
    ref = archive_reference(cur, *scope)
    origin = ref[1]
    rows = {name: [] for name in COLUMNS}
    rows["source"] = [(scope[2], "current_only", True)]
    for table in ("material", "observation", "raw_record", "field_value", "chart_score", "merge_input"):
        clause = {
            "material": " AND logical_name='current'",
            "observation": " AND ordinal=0 AND revision=%s",
        }.get(table, "")
        params = (*scope, proof.digest)
        if table == "observation":
            params += (origin,)
        cur.execute(
            f"""SELECT * FROM score.{table}
              WHERE (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s){clause}""",
            params,
        )
        rows[table] = [row[2:] for row in cur]
    if any(len(rows[table]) != 1 for table in ("material", "observation", "raw_record")):
        raise ValueError("missing anchor for current projection")
    return rows, origin


def promote_current(conn, source_run, target, key, *, base=None):
    """Copy an independent current only. Never downgrade an existing business source."""
    source_run, target = str(UUID(str(source_run))), str(UUID(str(target)))
    base = str(UUID(str(base))) if base else source_run
    if target in (base, source_run):
        raise ValueError("dedicated current run required")
    with transaction(conn, "score", "loader") as cur:
        cur.execute(
            """SELECT s.source_id FROM score.partition p JOIN score.source s USING(run_id,partition_key)
           WHERE p.run_id=%s AND p.partition_key=%s AND EXISTS(
             SELECT FROM score.migration_run WHERE run_id=%s AND source_system='runtime')
           FOR UPDATE OF p""",
            (source_run, key, target),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("unavailable source or inactive target")
        sid = row[0]
        if source_run != base:
            cur.execute(
                """SELECT 1 FROM score.difference d JOIN score.migration_run b USING(run_id)
              JOIN score.migration_run m ON (m.source_system,m.mapping_version)=(b.source_system,b.mapping_version)
              AND m.created_at>=b.created_at
              WHERE d.run_id=%s AND d.partition_key=%s AND d.issue='watermark_drift' AND m.run_id=%s""",
                (base, key, source_run),
            )
            if not cur.fetchone():
                raise ValueError("no drifted base partition")
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"score/{target}/{sid}",))
        proof = prove(cur, source_run, key, sid, base=base)
        cur.execute(
            """SELECT p.status,receipt.source_run,receipt.original_hash,s.digest
             FROM score.partition p LEFT JOIN score.promotion receipt USING(run_id,partition_key)
             LEFT JOIN score.current_seal s USING(run_id,partition_key)
             WHERE p.run_id=%s AND p.partition_key=%s FOR UPDATE OF p""",
            (target, key),
        )
        prior = cur.fetchone()
        if prior:
            if prior != ("verified", source_run, proof.original_hash, proof.digest):
                raise ValueError("prior current promotion does not match")
            return False
        source = (source_run, key, sid)
        rows, revision = _projection(cur, source, proof)
        expected = fingerprint(rows)
        cur.execute(
            """INSERT INTO score.partition(run_id,partition_key,expected_count,expected_hash,status)
            VALUES(%s,%s,%s,%s,'loading')""",
            (target, key, *expected),
        )
        cur.execute("INSERT INTO score.source VALUES (%s,%s,%s,'current_only',true)", (target, key, sid))
        for table in ("raw_record", "material", "observation", "chart_score", "field_value", "merge_input"):
            clause = {
                "material": " AND logical_name='current'",
                "observation": " AND ordinal=0 AND revision=%s",
            }.get(table, "")
            params = (target, *source, proof.digest)
            if table == "observation":
                params += (revision,)
            cols = ",".join(COLUMNS[table])
            cur.execute(
                f"""INSERT INTO score.{table}(run_id,partition_key,{cols})
                 SELECT %s,partition_key,{cols} FROM score.{table} WHERE
                  (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s){clause}""",
                params,
            )
        if _checksum(cur, target, key) != expected:
            raise ValueError("projection readback mismatch")
        cur.execute(
            """UPDATE score.partition SET status='verified',imported_count=%s,
            actual_hash=%s,updated_at=now() WHERE run_id=%s AND partition_key=%s""",
            (*expected, target, key),
        )
        cur.execute(
            """INSERT INTO score.promotion(run_id,partition_key,source_run,original_hash)
             VALUES(%s,%s,%s,%s)""",
            (target, key, source_run, proof.original_hash),
        )
        cur.execute(
            """INSERT INTO score.current_seal(run_id,partition_key,source_id,revision,digest,origin)
             VALUES(%s,%s,%s,%s,%s,%s)""",
            (
                target,
                key,
                sid,
                revision,
                proof.digest,
                "headless" if proof.kind == "headless" else "managed_current_only",
            ),
        )
        return True


def _read_application(conn, target, key, sid, proof):
    doc = ScoreRepository(conn, target).current(sid)
    with transaction(conn, "score") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (target,))
        cur.execute(
            """SELECT s.digest,score.read_object(s.run_id,s.partition_key,s.source_id,s.digest)
            FROM score.current_seal s WHERE s.run_id=%s AND s.partition_key=%s AND s.source_id=%s""",
            (target, key, sid),
        )
        row = cur.fetchone()
        if (
            not row
            or row[0] != proof.digest
            or row[1] is None
            or len(row[1]) != proof.byte_size
            or sha256(row[1]).hexdigest() != proof.digest
        ):
            raise ValueError("application readback checksum mismatch")
        if orjson.dumps(doc, option=orjson.OPT_SORT_KEYS) != orjson.dumps(
            orjson.loads(row[1]), option=orjson.OPT_SORT_KEYS
        ):
            raise ValueError("application typed document mismatch")
        cur.execute(
            """SELECT 1 FROM score.commit_record WHERE run_id=%s AND partition_key=%s
              UNION ALL SELECT 1 FROM score.observation WHERE run_id=%s AND partition_key=%s AND ordinal<>0 LIMIT 1""",
            (target, key, target, key),
        )
        if cur.fetchone():
            raise ValueError("unexpected publication or history")


def check(conn, source_run, target, *, delta=None, expected_sources=None, activate_projection=False):
    source_run, target = str(UUID(str(source_run))), str(UUID(str(target)))
    delta = str(UUID(str(delta))) if delta else None
    if target in (source_run, delta):
        raise ValueError("dedicated current run required")
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """SELECT 1 FROM score.source s LEFT JOIN score.current_seal seal
            USING (run_id,partition_key,source_id) WHERE s.run_id=%s
            AND (s.kind<>'current_only' OR seal.run_id IS NULL) LIMIT 1""",
            (target,),
        )
        if cur.fetchone():
            raise ValueError("dedicated current run required")
        rows = inventory(cur, source_run, delta)
        blocked, deletions = deletion_evidence(cur, source_run, delta)
        if expected_sources is not None and len(rows) != expected_sources:
            raise ValueError("source count mismatch")
    if activate_projection:
        activate(conn, "score", target)
    counts = Counter()
    excluded = Counter()
    digest = sha256()
    for key, sid, drift in rows:
        counts["sources"] += 1
        run = delta if drift else source_run
        if not sid or not run:
            excluded["unresolved_watermark" if drift else "missing_source"] += 1
            continue
        try:
            with transaction(conn, "score", "loader") as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                proof = prove(cur, run, key, sid, base=source_run, blocked=blocked)
        except Excluded as exc:
            excluded[str(exc)] += 1
            continue
        if activate_projection:
            fresh = promote_current(conn, run, target, key, base=source_run)
            counts["promoted" if fresh else "resumed"] += 1
        _read_application(conn, target, key, sid, proof)
        counts.update(
            {
                "trusted": 1,
                proof.kind: 1,
                "current_bytes": proof.byte_size,
                "charts": proof.charts,
                "delta_used": int(drift),
            }
        )
        digest.update(f"{key}\t{proof.kind}\t{proof.digest}\t{proof.byte_size}\n".encode())
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("""SELECT count(*) FROM score.source WHERE run_id=%s""", (target,))
        if cur.fetchone()[0] != counts["trusted"]:
            raise ValueError("unexpected source in current-only run")
    return dict(counts=counts, excluded=excluded, deletions=deletions, sha256=digest.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--delta")
    parser.add_argument("--expected-sources", type=int)
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    if not run_id():
        raise ValueError("set TAIKO_DA2_RUN_ID to a dedicated QA UUID")
    with laboratory() as conn:
        if args.activate:
            install(conn, "score", SQL / "score.sql")
        print(
            json.dumps(
                check(
                    conn,
                    args.run,
                    run_id(),
                    delta=args.delta,
                    expected_sources=args.expected_sources,
                    activate_projection=args.activate,
                ),
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
