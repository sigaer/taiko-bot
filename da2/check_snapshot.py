"""Reconcile sealed snapshot files with the actual per-scope PG receipts, without exporting identifiers."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID
from .db import laboratory, transaction
from .import_growth import inventory

DOMAINS = {"portfolio": "portfolio", "practice": "score", "growth": "growth", "viewer": "archive"}


def partition_summary(cur, domain, run):
    cur.execute(
        f"""SELECT partition_key,expected_count,imported_count,expected_hash,actual_hash,status,difference_count
        FROM {domain}.partition WHERE run_id=%s ORDER BY partition_key COLLATE "C" """,
        (run,),
    )
    rows = cur.fetchall()
    if not rows:
        raise ValueError("no partitions")
    expected = sha256()
    actual = sha256()
    for key, n, m, a, b, _, _ in rows:
        for h, count, digest in ((expected, n, a), (actual, m, b)):
            h.update(json.dumps([key, count, digest], separators=(",", ":")).encode() + b"\n")
    return dict(
        run=run,
        partitions=len(rows),
        verified=sum(r[5] == "verified" for r in rows),
        differences=sum(r[6] for r in rows),
        expected_count=sum(r[1] for r in rows),
        imported_count=sum(r[2] for r in rows),
        expected_hash=expected.hexdigest(),
        actual_hash=actual.hexdigest(),
    )


def reconcile(conn, root, runs):
    scoped, groups, checks = inventory(root)
    # Original batch used a content-only seal. Require an exact one-to-one scope AND digest
    # comparison against the already imported receipts before accepting an old seal.
    original = sha256(b"".join(sorted(checks.values()))).hexdigest()
    stamp = (root / "sealed").read_text()
    if stamp not in (original, scoped):
        raise ValueError("invalid snapshot")
    result = dict(seal=stamp, scope_sha256=scoped, files=len(checks), domains={})
    for family, domain in DOMAINS.items():
        run = str(UUID(runs[family]))
        with transaction(conn, domain, "loader") as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            report = partition_summary(cur, domain, run)
            result["domains"][family] = report
            if family == "viewer":
                continue
            cur.execute(
                f"SELECT source_snapshot FROM {domain}.migration_run WHERE run_id=%s AND source_system='sqlite-offline'",
                (run,),
            )
            if cur.fetchone() != (stamp,):
                raise ValueError("incorrect snapshot")
            expected = {
                k: checks[path.relative_to(root).as_posix()].hex() for k, path in groups[family].items()
            }
            if family == "growth":
                cur.execute(
                    "SELECT original_bytes FROM growth.ledger_row WHERE run_id=%s AND relation_name='manifest'",
                    (run,),
                )
                rows = [("growth", json.loads(bytes(raw))["source_sha256"]) for (raw,) in cur]
            else:
                cur.execute(f"SELECT scope_key,source_hash FROM {domain}.shard WHERE run_id=%s", (run,))
                rows = cur.fetchall()
            if len(rows) != len(expected) or dict(rows) != expected or report["partitions"] != len(rows):
                raise ValueError("scope or file mismatch")
            report.update(
                matched_files=len(rows), source_bytes=sum(p.stat().st_size for p in groups[family].values())
            )
    result["passed"] = all(
        r["verified"] == r["partitions"] and not r["differences"] and r["expected_hash"] == r["actual_hash"]
        for r in result["domains"].values()
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    for name in DOMAINS:
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    with laboratory() as conn:
        report = reconcile(conn, args.root, vars(args))
        print(json.dumps(report, sort_keys=True))
        if not report["passed"]:
            raise SystemExit(2)
