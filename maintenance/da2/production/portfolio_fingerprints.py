"""Bring the recommendation state's score fingerprints in line with da2_slim.

``portfolio.live_batches`` and ``portfolio.live_publication_head`` remember the
publication a player's recommendations were built on as (snapshot, sequence,
fingerprint).  The fingerprint is a digest of the current document.  A source
whose current came from the pre-cutover store keeps its publication identity,
but its document is now rebuilt from ``chart_score`` in canonical row order, so
the stored digest no longer matches and every precompute attempt for that
player fails with ``conflicting publication identity``.

For each scope whose stored snapshot is still the slim source's commit, this
rewrites the fingerprint (and, for the publication head, the sequence) to the
slim values.  Batch material, baselines and state are never touched; a scope
whose publication has moved on is left alone.  Every changed row is copied into
the report first.  Without ``--apply`` nothing is written.

Run it after ``da2.slim.migrate`` or ``da2.slim.backfill``.
"""

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from uuid import UUID


def plan(cur, run):
    from da2.slim import catalog as slim_catalog
    from da2.slim import repository as slim
    from taiko_bot.catalog_identity import normalize_score_payload
    from taiko_bot.portfolio.acceptance import digest

    aliases = slim_catalog.legacy_map(cur)
    cur.execute(
        """SELECT DISTINCT ON (scope_key) scope_key,snapshot,fingerprint,sequence
           FROM portfolio.live_batches WHERE run_id=%s ORDER BY scope_key,rowid DESC""",
        (run,),
    )
    batches = cur.fetchall()
    cur.execute(
        """SELECT scope_key,snapshot,fingerprint,sequence
           FROM portfolio.live_publication_head WHERE run_id=%s""",
        (run,),
    )
    heads = {row[0]: row[1:] for row in cur.fetchall()}
    counts = Counter(scopes=len(set(heads) | {row[0] for row in batches}))
    current = {}

    def slim_identity(scope):
        if scope not in current:
            manifest = slim.manifest(cur, scope)
            document = slim.current_document(cur, scope)
            current[scope] = None if manifest is None or document is None else (
                manifest["commitId"], manifest["sequence"],
                digest(normalize_score_payload(document, aliases)),
            )
        return current[scope]

    changes = []
    for scope, snapshot, fingerprint, sequence in batches:
        identity = slim_identity(scope)
        if identity is None:
            counts["batch_without_current"] += 1
        elif identity[0] != snapshot:
            counts["batch_on_other_publication"] += 1
        elif identity[1] != sequence:
            # A batch's sequence orders its intervals; never rewrite it here.
            counts["batch_sequence_differs"] += 1
        elif identity[2] == fingerprint:
            counts["batch_consistent"] += 1
        else:
            changes.append({"table": "live_batches", "scope": scope, "snapshot": snapshot,
                            "sequence": sequence, "fingerprint": fingerprint,
                            "new_sequence": sequence, "new_fingerprint": identity[2]})
    for scope, (snapshot, fingerprint, sequence) in sorted(heads.items()):
        identity = slim_identity(scope)
        if identity is None:
            counts["head_without_current"] += 1
        elif identity[0] != snapshot:
            counts["head_on_other_publication"] += 1
        elif identity[1:] == (sequence, fingerprint):
            counts["head_consistent"] += 1
        else:
            if identity[1] != sequence:
                counts["head_sequence_differs"] += 1
            changes.append({"table": "live_publication_head", "scope": scope,
                            "snapshot": snapshot, "sequence": sequence,
                            "fingerprint": fingerprint, "new_sequence": identity[1],
                            "new_fingerprint": identity[2]})
    return changes, counts


def backup(cur, run, changes):
    scopes = sorted({item["scope"] for item in changes})
    saved = {}
    for table, columns in (
        ("live_batches", "id,snapshot,fingerprint,sequence,material,baseline,state,scope_key,rowid"),
        ("live_publication_head", "id,sequence,snapshot,fingerprint,baseline,scope_key"),
    ):
        cur.execute(
            f"SELECT {columns} FROM portfolio.{table} WHERE run_id=%s AND scope_key=ANY(%s)"
            " ORDER BY scope_key",
            (run, scopes),
        )
        names = columns.split(",")
        saved[table] = [dict(zip(names, row)) for row in cur.fetchall()]
    return saved


def migrate(conn, run_id, *, apply=False, report_path=None):
    run = str(UUID(str(run_id)))
    cur = conn.cursor()
    try:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
        changes, counts = plan(cur, run)
        report = {"run_id": run, "applied": False, "counts": dict(counts),
                  "changes": changes, "backup": backup(cur, run, changes) if changes else {}}
        updated = Counter()
        for item in changes:
            # The old values are part of the predicate: a concurrent writer wins.
            cur.execute(
                f"""UPDATE portfolio.{item['table']} SET fingerprint=%s,sequence=%s
                    WHERE run_id=%s AND scope_key=%s AND snapshot=%s AND fingerprint=%s
                      AND sequence IS NOT DISTINCT FROM %s""",
                (item["new_fingerprint"], item["new_sequence"], run, item["scope"],
                 item["snapshot"], item["fingerprint"], item["sequence"]),
            )
            updated[item["table"]] += cur.rowcount
        report["updated"] = dict(updated)
        if apply:
            conn.commit()
            report["applied"] = True
        else:
            conn.rollback()
    except BaseException:
        conn.rollback()
        raise
    finally:
        cur.close()
    if report_path is not None:
        path = Path(report_path)
        temporary = path.with_name("." + path.name + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, default=str), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True, help="libpq service name (administrative)")
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path,
                        help="plan and a copy of every row that changes; keep it private")
    parser.add_argument("--bot-root", type=Path,
                        help="directory that holds the da2 and taiko_bot packages")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.bot_root or Path(__file__).resolve().parents[3]))
    import psycopg2

    conn = psycopg2.connect(service=args.service, connect_timeout=10,
                            application_name="da2-portfolio-fingerprints")
    try:
        report = migrate(conn, args.run_id, apply=args.apply, report_path=args.report)
    finally:
        conn.close()
    print(json.dumps({"applied": report["applied"], "counts": report["counts"],
                      "planned": len(report["changes"]), "updated": report["updated"]},
                     ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
