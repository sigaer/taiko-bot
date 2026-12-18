"""Compare pre-change PB-cohort membership with the slim source projection."""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
from uuid import UUID
import psycopg2
from da2.slim import catalog as slim_catalog, repository as slim


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    run = str(args.run_id)
    at = datetime.now(timezone.utc)
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-cohort-validate", connect_timeout=10)
    report = {}
    try:
        from da2.slim import legacy
        from taiko_bot.portfolio import pg_cohort
        with conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            old = legacy.current_documents(cur, run)
            new = slim.current_sources(cur)
            aliases = slim_catalog.legacy_map(cur)
            old_filtered = {
                doc.document_id: doc for doc in old.values()
                if doc.writer_source in ("wahlap", "hiroba")
                and doc.source_id.isascii() and doc.source_id.isdecimal()
                and (len(doc.source_id) == 12 if doc.writer_source == "hiroba" else 5 <= len(doc.source_id) <= 11)
                and doc.source_account in (None, doc.source_id)
                and doc.full_state in ("full", "unknown")
                and doc.mtime_ns <= at.timestamp() * 1e9
            }
            fields = {}
            old_edit_documents = set()
            if old_filtered:
                cur.execute(
                    """SELECT document_id,path,kind,text_value,integer_value,boolean_value
                       FROM score.field_value_compact WHERE document_id=ANY(%s) AND
                       (path IN ('/profile/userid','/_meta/source','/songs','/songs_removed','/_meta/full',
                                 '/_meta/merge_topology','/_meta/mergeTopology','/_meta/member_ids')
                        OR path LIKE '/songs/%%/_manual_override')""",
                    (list(old_filtered),),
                )
                for did, path, kind, text, integer, flag in cur:
                    fields.setdefault(did, {})[path] = (kind, text, integer, flag)
                    if path.endswith("/_manual_override") and flag is not False:
                        old_edit_documents.add(did)
            old_members = {}
            for did, doc in old_filtered.items():
                f = fields.get(did, {})
                if (f.get("/profile/userid", (None, None))[1] == doc.source_id
                        and f.get("/_meta/source", (None, None))[1] == doc.writer_source
                        and f.get("/songs", (None,))[0] == "array"
                        and ("/_meta/full" not in f or f["/_meta/full"][3] is True)
                        and all(k not in f or f[k][:3] == ("array", None, 0)
                                for k in ("/songs_removed", "/_meta/merge_topology",
                                          "/_meta/mergeTopology", "/_meta/member_ids"))):
                    old_members[did] = doc
            unknown = [did for did, doc in old_members.items() if doc.full_state == "unknown"]
            if unknown:
                cur.execute(
                    """SELECT document_id,count(*),bool_and(operation='upsert' AND song_no IS NOT NULL
                          AND level BETWEEN 1 AND 5)
                       FROM score.chart_score_compact WHERE document_id=ANY(%s) GROUP BY document_id""",
                    (unknown,),
                )
                valid = {did for did, n, ok in cur if ok and n == fields[did]["/songs"][2]}
                for did in set(unknown) - valid:
                    old_members.pop(did, None)
            new_members, new_ratings, new_locks, new_edits = pg_cohort._members(
                cur, run, new, at, set(), aliases, None
            )
            old_ids = {doc.source_id for doc in old_members.values()}
            new_ids = set(new_members)
            old_member_sources = [doc.source_id for doc in old_members.values()]
            old_member_digests = [doc.digest for doc in old_members.values()]
            cur.execute(
                """SELECT DISTINCT ON (d.source_id) d.source_id,m.payload->'rating'
                   FROM unnest(%s::text[],%s::text[]) AS d(source_id,digest)
                   JOIN score.daily_measurement m ON m.run_id=%s AND m.source_id=d.source_id
                     AND m.namespace='v1-top20' AND m.day <= (%s AT TIME ZONE 'Asia/Shanghai')::date
                     AND jsonb_typeof(m.payload->'rating')='number'
                   LEFT JOIN da2_slim.score_snapshot sp ON sp.source_id=m.source_id
                     AND sp.snapshot_key=m.payload->'bxx'->>'source'
                   WHERE coalesce(sp.payload->'origin'->>'source_digest',
                                  m.payload->'bxx'->>'source')=d.digest
                   ORDER BY d.source_id,m.day DESC""",
                (old_member_sources, old_member_digests, run, at),
            )
            old_ratings = {
                source: value for source, value in cur
                if isfinite(value) and value > 0
            }
            cur.execute(
                "SELECT DISTINCT taiko_id FROM score.web_song_locks WHERE run_id=%s AND is_locked=1",
                (run,),
            )
            old_lock_sources = {row[0] for row in cur}
            old_edit_sources = {
                doc.source_id for did, doc in old_filtered.items()
                if did in old_edit_documents
            }
            old_mixed = old_lock_sources | old_edit_sources
            old_ratings = {k: v for k, v in old_ratings.items() if k not in old_mixed}
            new_lock_sources = {source for source, _, _ in new_locks}
            new_edit_sources = {source for source, _, _ in new_edits}
            new_mixed = new_lock_sources | new_edit_sources
            old_by_source = {doc.source_id: doc for doc in old.values()}
            def details(source_id):
                doc = old_by_source.get(source_id)
                src = new.get(source_id)
                return {
                    "source_id": source_id,
                    "old_kind": doc.kind if doc else None,
                    "old_writer_source": doc.writer_source if doc else None,
                    "old_source_account": doc.source_account if doc else None,
                    "old_full_state": doc.full_state if doc else None,
                    "new_writer_source": src.writer_source if src else None,
                    "new_source_account": src.source_account if src else None,
                    "new_full_state": src.full_state if src else None,
                }
            report.update({
                "at": at.isoformat(),
                "old_filtered": len(old_filtered),
                "old_members": len(old_ids),
                "new_members": len(new_ids),
                "missing": sorted(old_ids - new_ids)[:100],
                "extra": sorted(new_ids - old_ids)[:100],
                "missing_count": len(old_ids - new_ids),
                "extra_count": len(new_ids - old_ids),
                "ratings_compared": len(old_ratings),
                "ratings_equal": old_ratings == new_ratings,
                # Which sources differ: after the cutover these are the ones a
                # runtime update has since rewritten.
                "rating_difference_sources": sorted(
                    source for source in set(old_ratings) | set(new_ratings)
                    if old_ratings.get(source) != new_ratings.get(source)
                )[:100],
                "old_ratings": len(old_ratings),
                "new_ratings": len(new_ratings),
                "old_mixed": len(old_mixed),
                "new_mixed": len(new_mixed),
                "old_locks": len(old_lock_sources),
                "new_locks": len(new_lock_sources),
                "old_edits": len(old_edit_sources),
                "new_edits": len(new_edit_sources),
                "locks_equal": old_lock_sources == new_lock_sources,
                "edits_equal": old_edit_sources == new_edit_sources,
                "mixed_equal": old_mixed == new_mixed,
                "old_initial_kinds": {
                    "full": sum(doc.full_state == "full" for doc in old_members.values()),
                    "unknown": sum(doc.full_state == "unknown" for doc in old_members.values()),
                },
                "extra_details": [details(sid) for sid in sorted(new_ids - old_ids)[:100]],
                "missing_details": [details(sid) for sid in sorted(old_ids - new_ids)[:100]],
            })
    finally:
        conn.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps({"old": report["old_members"], "new": report["new_members"],
                      "missing": report["missing_count"], "extra": report["extra_count"],
                      "ratings_equal": report["ratings_equal"],
                      "ratings": [report["old_ratings"], report["new_ratings"]],
                      "locks_equal": report["locks_equal"],
                      "edits_equal": report["edits_equal"],
                      "mixed_equal": report["mixed_equal"]},
                     ensure_ascii=False, sort_keys=True))

if __name__ == "__main__":
    main()
