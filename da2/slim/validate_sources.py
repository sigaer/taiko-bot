"""Compare old current-document metadata with the slim source projection."""
from __future__ import annotations
import argparse, json
from collections import Counter, defaultdict
from pathlib import Path
from uuid import UUID
import psycopg2
from da2.slim import repository as slim


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    run = str(args.run_id)
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-source-validate", connect_timeout=10)
    report = {}
    try:
        from da2.score_repo import ScoreRepository
        with conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            old = ScoreRepository.current_documents(cur, run)
            new = slim.current_sources(cur)
            report["old"] = len(old)
            report["new"] = len(new)
            report["ids_equal"] = set(old) == set(new)
            cur.execute(
                """SELECT s.id,sp.payload->'origin'->>'source_digest',
                          sp.payload->'origin'->>'full_state',
                          sp.payload->'origin'->>'writer_source',
                          sp.payload->'origin'->>'source_account'
                   FROM da2_slim.score_source s JOIN da2_slim.score_snapshot sp
                     ON sp.source_id=s.id AND sp.snapshot_key=s.last_snapshot_key
                   WHERE s.extra->>'current_present'='true'"""
            )
            origin = {row[0]: row[1:] for row in cur}
            cur.execute(
                """SELECT h.source_id,h.commit_id,b.sequence,b.parent_id,b.request_digest
                   FROM score.head h JOIN score.business_revision b
                     ON b.run_id=h.run_id AND b.partition_key=h.partition_key
                    AND b.source_id=h.source_id AND b.commit_id=h.commit_id
                   WHERE h.run_id=%s""", (run,)
            )
            heads = {row[0]: row[1:] for row in cur}
            c = {name: Counter() for name in (
                "old_storage_kind", "new_kind", "new_region", "full_state_mapping",
                "kind_cross_tab", "new_writer_fallback", "new_account_fallback",
            )}
            mismatches = Counter()
            samples = defaultdict(list)
            for sid, doc in old.items():
                src = new.get(sid)
                if src is None:
                    continue
                c["old_storage_kind"][doc.kind] += 1
                c["new_kind"][src.kind] += 1
                c["new_region"][src.region] += 1
                c["kind_cross_tab"][f"{doc.kind}->{src.kind}"] += 1
                origin_digest, origin_full, origin_writer, origin_account = origin.get(sid, (None,) * 4)
                c["full_state_mapping"][f"{doc.full_state}->{src.full_state}"] += 1
                if origin_digest != doc.digest:
                    mismatches["digest"] += 1
                if src.mtime_ns != doc.mtime_ns:
                    mismatches["mtime"] += 1
                if src.ctime_ns != doc.ctime_ns:
                    mismatches["ctime"] += 1
                if origin_writer != doc.writer_source:
                    mismatches["writer"] += 1
                if origin_account != doc.source_account:
                    mismatches["account"] += 1
                if src.writer_source != doc.writer_source:
                    c["new_writer_fallback"][f"{doc.writer_source}->{src.writer_source}"] += 1
                if src.source_account != doc.source_account:
                    c["new_account_fallback"][f"{doc.source_account}->{src.source_account}"] += 1
                if doc.kind == "managed":
                    head = heads.get(sid)
                    if head is None:
                        mismatches["head_missing"] += 1
                    else:
                        commit, sequence, parent, request = head
                        if (src.commit_id, src.sequence, src.parent, src.request_hash) != (
                                commit, sequence, parent, request):
                            mismatches["head_mismatch"] += 1
                            if len(samples["head_mismatch"]) < 20:
                                samples["head_mismatch"].append({
                                    "source_id": sid,
                                    "old": [commit, sequence, parent, request],
                                    "new": [src.commit_id, src.sequence, src.parent, src.request_hash],
                                })
                if len(samples["old_kind_to_new"]) < 100:
                    if len(samples["old_kind_to_new"]) < 20:
                        samples["old_kind_to_new"].append({
                            "source_id": sid, "old_kind": doc.kind, "new_kind": src.kind,
                            "writer_source": doc.writer_source, "source_account": doc.source_account,
                            "full_state": doc.full_state, "new_full_state": src.full_state,
                        })
            report["counts"] = {name: dict(value) for name, value in c.items()}
            report["samples"] = dict(samples)
            report["origin_counts"] = {
                "digest_mismatches": mismatches["digest"],
                "mtime_mismatches": mismatches["mtime"],
                "ctime_mismatches": mismatches["ctime"],
                "writer_mismatches": mismatches["writer"],
                "account_mismatches": mismatches["account"],
                "new_writer_fallbacks": sum(c["new_writer_fallback"].values()),
                "new_account_fallbacks": sum(c["new_account_fallback"].values()),
                "head_missing": mismatches["head_missing"],
                "head_mismatches": mismatches["head_mismatch"],
            }
    finally:
        conn.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps({"old": report["old"], "new": report["new"], "origin_counts": report["origin_counts"],
                      "full_state_mapping": report["counts"].get("full_state_mapping")}, ensure_ascii=False, sort_keys=True))

if __name__ == "__main__":
    main()
