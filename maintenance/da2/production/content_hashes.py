"""Make every stored observation readable by the hash its manifest gives.

A source's manifest and receipts name each object by ``origin.content_sha256``
and ``origin.content_bytes``; ``slim.read_object`` returns the stored document
as PostgreSQL renders it, and both the Bot and the Viewer verify those bytes
against the reference.  The reference must therefore be the digest of the
stored rendering.

The six-table migration stamped the observations it took from the old head
(snapshot keys ``legacy-observation:*``) with the digest of the *original file*
instead, which is also kept in ``origin.source_digest``.  No stored bytes hash
to it, so every verified read of such an object failed: an update that had to
read back an earlier publication answered "更新暂不可用", and a history page
that reached such a file answered 503.

This rewrites ``content_sha256``/``content_bytes`` of every snapshot whose
stored rendering does not hash to its reference.  The document, the original
digest and every other origin field are left alone.  It works source by
source in short transactions and can be stopped and run again.  Without
``--apply`` it only counts.
"""

import argparse
import json
import sys
from uuid import UUID

RENDERED = "convert_to((payload->'data')::text,'UTF8')"
STALE = f"""payload->'origin' ? 'content_sha256' AND payload->'data' IS NOT NULL
    AND payload->'data' <> 'null'::jsonb
    AND payload->'origin'->>'content_sha256' <> encode(sha256({RENDERED}),'hex')"""


def survey(cur):
    cur.execute(
        f"""SELECT split_part(snapshot_key,':',1), count(*),
                   count(*) FILTER (WHERE {STALE}), count(DISTINCT source_id) FILTER (WHERE {STALE})
            FROM da2_slim.score_snapshot WHERE payload->'origin' ? 'content_sha256'
            GROUP BY 1 ORDER BY 1"""
    )
    return [dict(kind=kind, snapshots=total, stale=stale, sources=sources)
            for kind, total, stale, sources in cur.fetchall()]


def restamp(conn, run_id, *, apply=False, batch=20, log=None):
    run = str(UUID(str(run_id)))
    with conn, conn.cursor() as cur:
        before = survey(cur)
        cur.execute(f"SELECT DISTINCT source_id FROM da2_slim.score_snapshot WHERE {STALE} ORDER BY 1")
        sources = [row[0] for row in cur.fetchall()]
    report = {"run_id": run, "applied": False, "before": before, "sources": len(sources), "updated": 0}
    if not apply:
        return report
    for start in range(0, len(sources), batch):
        group = sources[start:start + batch]
        with conn, conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='10s'")
            # The same lock an update of the source takes: a publication never
            # sees half of a source's references rewritten.
            for source_id in group:
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                            (f"score/{run}/{source_id}",))
            cur.execute(
                f"""UPDATE da2_slim.score_snapshot
                    SET payload=jsonb_set(jsonb_set(payload,'{{origin,content_sha256}}',
                          to_jsonb(encode(sha256({RENDERED}),'hex'))),
                        '{{origin,content_bytes}}',to_jsonb(octet_length({RENDERED})))
                    WHERE source_id=ANY(%s) AND {STALE}""",
                (group,),
            )
            report["updated"] += cur.rowcount
        if log:
            log({"sources_done": min(start + batch, len(sources)), "of": len(sources),
                 "updated": report["updated"]})
    with conn, conn.cursor() as cur:
        report["after"] = survey(cur)
    report["applied"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--service", required=True, help="libpq service name (administrative)")
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--batch", type=int, default=20, help="sources per transaction")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    import psycopg2

    conn = psycopg2.connect(service=args.service, connect_timeout=10,
                            application_name="da2-content-hashes")
    try:
        report = restamp(
            conn, args.run_id, apply=args.apply, batch=args.batch,
            log=lambda item: print(json.dumps(item), file=sys.stderr, flush=True),
        )
    finally:
        conn.close()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    remaining = sum(item["stale"] for item in report.get("after", report["before"]))
    return 0 if not args.apply or not remaining else 3


if __name__ == "__main__":
    sys.exit(main())
