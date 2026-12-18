"""Evict only the deterministic Portfolio import expansion of two closed DA2 laboratories."""
import argparse
from hashlib import sha256
import json
import os

import orjson

from da2.db import laboratory
from da2.relations import document, parse
from da2.shards import COLUMNS

TARGETS = {
    "/var/tmp/da2-score-1214": ("7719001375762850147", "18a7bab6-8e28-42c3-a085-387d3e18e390", 6230),
    "/var/tmp/da2-window-lab.C931zmi6": ("7719055934979178988", "7ac3f42c-c8a1-4e0e-a8ee-9145b1d230cd", 6428),
}
FIELDS = {"material", "baseline", "state", "body", "actions", "growth", "result"}


def require(ok):
    if not ok:
        raise ValueError("isolated staging scope or reconstruction mismatch")


def expand(relation, ordinal, digest, raw):
    require(sha256(raw).hexdigest() == digest)
    row = json.loads(bytes(raw))
    require(row[0] == ordinal)
    for key, value in zip(COLUMNS["portfolio"][relation], row[1:], strict=True):
        if key in FIELDS and value is not None:
            records = []
            document(records, f"{relation}/{ordinal}/{key}_document", parse(value))
            yield from records


def rebuild(cur, run, part):
    cur.execute("""SELECT relation_name,ordinal,digest,original_bytes FROM portfolio.export_line
                   WHERE run_id=%s AND partition_key=%s""", (run, part))
    for row in cur:
        yield from expand(*row)


def audit(conn, apply, action, expected_digest):
    from da2.engine import copy_rows

    system, prefix, line_count = TARGETS[os.environ["DA2_TEST_SOCKET"]]
    require(os.environ["DA2_TEST_DB"] == "da2_offline_test")
    require(os.readlink("/proc/self/ns/net") != os.readlink("/proc/1/ns/net"))
    restoring = action == "rebuild"
    table = "portfolio.evicted_document_node" if restoring else "portfolio.document_node"
    with conn, conn.cursor() as cur:
        if apply:
            cur.execute("SET TRANSACTION READ WRITE")
        else:
            cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("""SELECT system_identifier::text, (SELECT count(*) FROM pg_stat_activity
                     WHERE backend_type='client backend' AND pid<>pg_backend_pid()) FROM pg_control_system()""")
        found, clients = cur.fetchone()
        require(found == system and (not apply or clients == 0))
        cur.execute("SET LOCAL enable_seqscan=off")
        cur.execute("SET LOCAL enable_bitmapscan=off")
        if apply:
            cur.execute("LOCK TABLE portfolio.partition,portfolio.export_line," + table + " IN ACCESS EXCLUSIVE MODE NOWAIT")
        cur.execute("SELECT pg_total_relation_size(%s::regclass)", (table,))
        total = cur.fetchone()[0]
        cur.execute("""SELECT e.run_id::text, e.partition_key, count(*),
            bool_and(p.status='verified' AND p.expected_hash=p.actual_hash AND p.difference_count=0
                AND p.imported_count=p.expected_count) FROM portfolio.export_line e
            LEFT JOIN portfolio.partition p USING(run_id,partition_key) GROUP BY 1,2 ORDER BY 1,2""")
        parts = cur.fetchall()
        require(sum(t[2] for t in parts) == line_count and len({t[0] for t in parts}) == 1)
        require(all(run == prefix and ok for run, _, _, ok in parts))
        cur.execute("SELECT count(*) FROM " + table)
        original_count = cur.fetchone()[0]
        require((original_count == 0) == restoring)
        if restoring and apply:
            cur.execute("ALTER TABLE portfolio.evicted_document_node RENAME TO document_node")
        count = 0
        proof = sha256()
        for run, part, _, _ in parts:
            rows = sorted(rebuild(cur, run, part), key=lambda r: r[:2])
            if restoring and apply and rows:
                copy_rows(cur, "portfolio.document_node", (run, part), rows)
            proof.update(orjson.dumps((run, part, len(rows))))
            if restoring and not apply:
                for expected in rows:
                    proof.update(orjson.dumps(expected))
            else:
                with conn.cursor(name="staging_readback") as stream:
                    stream.itersize = 8192
                    stream.execute("""SELECT document_id,path,kind,string_value,numeric_text,flag
                        FROM portfolio.document_node WHERE run_id=%s AND partition_key=%s
                        ORDER BY document_id,path""", (run, part))
                    for expected, actual in zip(rows, stream, strict=True):
                        require(actual == expected)
                        proof.update(orjson.dumps(actual))
            count += len(rows)
        require(count > 0 and (restoring or count == original_count))
        report = dict(action=action, applied=apply, table=table, path=os.environ["DA2_TEST_SOCKET"],
                      bytes_before=total, export_rows=line_count, partitions=len(parts),
                      expanded_rows=count, sha256=proof.hexdigest())
        if apply:
            require(proof.hexdigest() == expected_digest)
        print(json.dumps(report), flush=True)
        if apply and not restoring:
            cur.execute("TRUNCATE ONLY portfolio.document_node RESTRICT")
            # Refuse stale imports until rebuilt from the original bytes.
            cur.execute("ALTER TABLE portfolio.document_node RENAME TO evicted_document_node")


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--scope", choices=["taiko-full"], required=True)
    p.add_argument("action", choices=["evict", "rebuild"])
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    p.add_argument("--expected-digest")
    args = p.parse_args()
    require(not args.apply or bool(args.expected_digest))
    require(os.getenv("DA2_TEST_SOCKET") in TARGETS and not os.getenv("TAIKO_DA2_MODE"))
    with laboratory() as conn:
        audit(conn, args.apply, args.action, args.expected_digest)


if __name__ == "__main__":
    main()
