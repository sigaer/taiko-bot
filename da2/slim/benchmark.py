"""Read-path microbenchmarks on the isolated migrated copy."""
from __future__ import annotations
import argparse, json, statistics, time
from pathlib import Path
from uuid import UUID
import psycopg2
from da2.slim import catalog as slim_catalog, repository as slim


def timed(function, repeats):
    values = []
    for _ in range(repeats + 1):
        started = time.perf_counter()
        result = function()
        elapsed = time.perf_counter() - started
        values.append(elapsed)
        if result is not None:
            last = result
    return {"ms": round(statistics.median(values[1:]) * 1000, 3), "runs": len(values) - 1}, last


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    run = str(args.run_id)
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-benchmark", connect_timeout=10)
    report = {"run_id": run, "repeats": args.repeats}
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            def old_catalog():
                cur.execute("SELECT attributes FROM catalog.item WHERE run_id=%s AND name='song_data.json' ORDER BY ordinal", (run,))
                merged = [row[0] for row in cur]
                cur.execute("SELECT attributes FROM catalog.item WHERE run_id=%s AND name='song_data_raw.json' ORDER BY ordinal", (run,))
                raw = [row[0] for row in cur]
                return {"rows": len(merged), "raw": len(raw), "bytes": len(merged) + len(raw)}
            def new_catalog():
                merged, raw = slim_catalog.catalogue_rows(cur)
                return {"rows": len(merged), "raw": len(raw), "bytes": len(merged) + len(raw)}
            def new_view():
                cur.execute("SELECT attributes FROM da2_slim.song_data_item ORDER BY id")
                merged = [row[0] for row in cur]
                cur.execute("SELECT attributes FROM da2_slim.song_raw_item ORDER BY id")
                raw = [row[0] for row in cur]
                return {"rows": len(merged), "raw": len(raw), "bytes": len(merged) + len(raw)}
            report["catalog"] = {
                "old_items": timed(old_catalog, args.repeats)[0],
                "new_python": timed(new_catalog, args.repeats)[0],
                "new_views": timed(new_view, args.repeats)[0],
            }
            from da2.score_repo import ScoreRepository
            from da2.slim import legacy
            from taiko_bot.catalog_identity import normalize_score_payload
            aliases = slim_catalog.legacy_map(cur)
            old_docs = legacy.current_documents(cur, run)
            cur.execute("SELECT source_id,count(*) FROM da2_slim.chart_score GROUP BY source_id ORDER BY count(*),source_id")
            counts = cur.fetchall()
            if not counts:
                raise ValueError("no current scores")
            picks = {
                "small": counts[0],
                "median": counts[len(counts)//2],
                "p90": counts[min(len(counts)-1, int(len(counts)*0.9))],
                "max": counts[-1],
            }
            report["scores"] = {}
            for name, (source_id, chart_count) in picks.items():
                old_reference = old_docs.get(source_id)
                def old_read(source_id=source_id, old_reference=old_reference):
                    reference = legacy.current_documents(cur, run, [source_id]).get(source_id)
                    doc = ScoreRepository.load_current(cur, reference)
                    return normalize_score_payload(doc, aliases)
                def new_read(source_id=source_id):
                    return slim.current_document(cur, source_id)
                old_result = timed(old_read, args.repeats)
                new_result = timed(new_read, args.repeats)
                report["scores"][name] = {
                    "source_id": source_id, "chart_score_rows": chart_count,
                    "old_ms": old_result[0]["ms"], "new_ms": new_result[0]["ms"],
                    "old_song_rows": len(old_result[1].get("songs", [])),
                    "new_song_rows": len(new_result[1].get("songs", [])),
                }
            cur.execute("SELECT now()")
            report["database_now"] = cur.fetchone()[0].isoformat()
        conn.commit()
    finally:
        conn.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps(report, ensure_ascii=False, default=str, sort_keys=True))

if __name__ == "__main__":
    main()
