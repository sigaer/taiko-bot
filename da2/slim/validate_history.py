"""Compare the old visible-history rule with the slim current history index."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from uuid import UUID
import psycopg2
from da2.slim import repository as slim


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--sample", type=int, default=100)
    args = parser.parse_args()
    run = str(args.run_id)
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-history-validate", connect_timeout=10)
    report = {"run_id": run}
    try:
        from da2.score_repo import ScoreRepository
        with conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            docs = ScoreRepository.current_documents(cur, run)
            cur.execute(
                """SELECT o.source_id,o.logical_name,
                          convert_from(r.original_bytes,'UTF8')::jsonb->'_meta'->>'baseline_original_sha256'
                   FROM score.observation o JOIN score.head h
                     ON h.run_id=o.run_id AND h.partition_key=o.partition_key AND h.source_id=o.source_id
                   JOIN score.raw_record r ON r.run_id=o.run_id AND r.partition_key=o.partition_key
                     AND r.source_id=o.source_id AND r.digest=o.digest
                   WHERE o.run_id=%s AND o.logical_name LIKE 'history/%%'
                     AND o.revision=h.commit_id""", (run,)
            )
            head_history = {}
            head_meta = {}
            for sid, name, meta in cur:
                if sid not in docs:
                    continue
                head_history.setdefault(sid, set()).add(name)
                head_meta[(sid, name)] = meta
            cur.execute(
                """SELECT h.source_id,h.logical_name FROM score.history_snapshot h
                   WHERE h.run_id=%s AND NOT EXISTS (SELECT FROM score.tombstone t
                     WHERE (t.run_id,t.partition_key,t.source_id,t.logical_name)=
                           (h.run_id,h.partition_key,h.source_id,h.logical_name))""", (run,)
            )
            recovered = {}
            for sid, name in cur:
                if sid in docs:
                    recovered.setdefault(sid, set()).add(name)
            cur.execute(
                """SELECT source_id,baseline_digest,matches_current,files,gaps
                   FROM score.history_recovery WHERE run_id=%s""", (run,)
            )
            recoveries = {row[0]: row[1:] for row in cur}
            expected = {}
            suppressed = []
            for sid in sorted(docs):
                receipt = set(head_history.get(sid, ()))
                recovery = recoveries.get(sid)
                extra = set(recovered.get(sid, ())) - receipt if recovery else set()
                if recovery:
                    baseline, matches, files, gaps = recovery
                    if matches and extra and len(extra) == (files or 0) - (gaps or 0):
                        for key in list(receipt - extra):
                            if (key.startswith("history/") and baseline
                                    and "_legacy-baseline_" + baseline[:16] in key
                                    and head_meta.get((sid, key)) == baseline):
                                receipt.discard(key)
                                suppressed.append((sid, key))
                expected[sid] = receipt | extra
            new = {}
            mismatches = []
            for sid in sorted(expected):
                manifest = slim.manifest(cur, sid) or {}
                names = {key for key in manifest.get("files", {}) if key.startswith("history/")}
                new[sid] = names
                if names != expected[sid]:
                    mismatches.append({
                        "source_id": sid,
                        "missing": sorted(expected[sid] - names)[:10],
                        "extra": sorted(names - expected[sid])[:10],
                    })
            report["sources"] = len(expected)
            report["old_history_files"] = sum(len(v) for v in expected.values())
            report["new_history_files"] = sum(len(v) for v in new.values())
            report["suppressed_legacy_baselines"] = suppressed[:100]
            report["name_mismatch_count"] = len(mismatches)
            report["name_mismatches"] = mismatches[:100]
            # Compare payloads for a deterministic sample of old-visible names.
            candidates = sorted(((sid, name) for sid, names in expected.items() for name in names),
                                key=lambda item: __import__("hashlib").md5((item[0] + "/" + item[1]).encode()).hexdigest())
            checked = equal = 0
            bad = []
            for sid, name in candidates[:args.sample]:
                if name in head_history.get(sid, set()):
                    cur.execute(
                        """SELECT convert_from(r.original_bytes,'UTF8')::jsonb FROM score.observation o
                           JOIN score.head h USING(run_id,partition_key,source_id)
                           JOIN score.raw_record r ON r.run_id=o.run_id AND r.partition_key=o.partition_key
                             AND r.source_id=o.source_id AND r.digest=o.digest
                           WHERE o.run_id=%s AND o.source_id=%s AND o.revision=h.commit_id
                             AND o.logical_name=%s""", (run, sid, name))
                    row = cur.fetchone()
                    old = row[0] if row else None
                else:
                    cur.execute(
                        """SELECT payload FROM score.history_snapshot
                           WHERE run_id=%s AND source_id=%s AND logical_name=%s""", (run, sid, name))
                    row = cur.fetchone()
                    old = row[0] if row else None
                manifest = slim.manifest(cur, sid) or {}
                ref = manifest.get("files", {}).get(name)
                if ref is None:
                    bad.append({"source_id": sid, "name": name, "reason": "missing_new_ref"})
                    continue
                new_payload = json.loads(slim.read_object(cur, sid, ref["sha256"]))
                checked += 1
                if new_payload == old:
                    equal += 1
                elif len(bad) < 20:
                    bad.append({"source_id": sid, "name": name, "reason": "payload_diff"})
            report["sample"] = {"checked": checked, "equal": equal, "mismatches": bad}
    finally:
        conn.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps({k: report[k] for k in ("sources", "old_history_files", "new_history_files",
           "name_mismatch_count", "sample")}, ensure_ascii=False, sort_keys=True))

if __name__ == "__main__":
    main()
