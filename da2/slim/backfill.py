"""Repair sources the one-time migration excluded although the old runtime served them.

The migration selected valid currents with the runtime predicate on an
administrative connection (see ``da2.slim.legacy``).  A source whose
preserved seal had been superseded by a native publication was therefore
written as ``excluded`` with no current scores and no history.

This tool reads only the retained old tables and writes only da2_slim (plus
the daily-measurement re-reference the migration also performs).  For every
old valid current that has no migrated current observation it either

* ``restore``: the slim source still has no current.  Write the source
  attributes, current rows, every observation/recovered snapshot and the
  source token exactly as the migration would have; or
* ``history_only``: the source was re-admitted and already holds a newer
  runtime current.  Add the old observations and history only.  The current
  rows, source attributes and token are never touched.

It is idempotent: a repaired source has its legacy current observation and
is not a candidate again.  Without ``--apply`` the transaction is rolled back
and only the report is written.  That rehearsal still takes each source's
admission lock while it runs; ``--survey`` is the lock-free, read-only
transaction to use against a live database first.  ``--restore-locked`` is a
separate, additive pass for sources the runtime rewrote before the repair, and
``--rebase-runtime`` joins the commits those sources published to their
restored history.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import psycopg2
from psycopg2.extras import Json, execute_values

from . import catalog as slim_catalog
from . import migrate as slim_migrate
from . import score as slim_score
from .legacy import CURRENT_REVISIONS

LOCK = "da2-slim-backfill"
MIGRATION_REASON = "legacy-source-without-verified-current"
ON_CONFLICT = " ON CONFLICT (source_id,snapshot_key) DO NOTHING"


def candidates(cur, run, only=None):
    """Old valid currents whose legacy current observation is not in da2_slim."""
    query = (
        "SELECT c.source_id,c.kind,c.revision FROM (" + CURRENT_REVISIONS + ") c"
        " WHERE NOT EXISTS (SELECT 1 FROM da2_slim.score_snapshot sp"
        "   WHERE sp.source_id=c.source_id"
        "     AND sp.snapshot_key='legacy-observation:'||c.revision||':0')"
    )
    args = [run]
    if only is not None:
        query += " AND c.source_id=ANY(%s)"
        args.append(list(only))
    cur.execute(query + " ORDER BY c.source_id", args)
    return cur.fetchall()


def _state(cur, source_id, *, lock=True):
    cur.execute(
        """SELECT kind,region,last_snapshot_key,extra,
                  (SELECT count(*) FROM da2_slim.chart_score cs WHERE cs.source_id=s.id)
           FROM da2_slim.score_source s WHERE id=%s""" + (" FOR UPDATE" if lock else ""),
        (source_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return {"kind": row[0], "region": row[1], "last_snapshot_key": row[2],
            "extra": dict(row[3] or {}), "scores": row[4]}


def _mode(state):
    """Decide what may be written for one slim source; (mode, skip_reason)."""
    if state is None:
        return "restore", None
    extra = state["extra"]
    if extra.get("deleted"):
        return None, "deleted_after_cutover"
    if extra.get("excluded") and extra.get("exclusion_reason") != MIGRATION_REASON:
        return None, "excluded_for_another_reason"
    if extra.get("current_present") or state["last_snapshot_key"] or state["scores"]:
        return "history_only", None
    return "restore", None


def _locked_differences(cur, source_id, document, *, legacy, songs, charts, has_locks):
    """Locked charts whose pre-cutover value the re-admitted current replaced.

    The old writer kept a locked chart's previous row.  A source that was
    re-admitted with no previous current lost that protection once; report
    those charts instead of silently rewriting a live current.
    """
    if not has_locks:
        return []
    cur.execute(
        "SELECT DISTINCT song_no,level FROM score.web_song_locks WHERE taiko_id=%s AND is_locked=1"
        " ORDER BY 1,2",
        (source_id,),
    )
    locks = cur.fetchall()
    if not locks:
        return []
    rows, _, _ = slim_score.project_rows(cur, document, legacy=legacy, songs=songs, charts=charts)
    old = {row[0]: row[1:] for row in rows}
    different = []
    for song_no, level in locks:
        song_id = legacy.get(int(song_no), int(song_no))
        chart_id = charts.get((song_id, int(level), "single"))
        if chart_id is None or chart_id not in old:
            continue
        cur.execute(
            "SELECT " + ",".join(slim_score.METRICS) + ",extra FROM da2_slim.chart_score"
            " WHERE source_id=%s AND chart_id=%s",
            (source_id, chart_id),
        )
        new = cur.fetchone()
        expected = old[chart_id]
        if new is None or tuple(new[:-1]) != tuple(expected[:-1]) or (new[-1] or {}) != expected[-1]:
            different.append({"song_id": song_id, "course": int(level)})
    return different


def _remaining(cur, run, skipped):
    """Why each source that is still excluded has no old valid current.

    ``repairable`` means the old runtime did serve it and this run left it
    alone (``--source`` did not select it); ``unexplained`` means no rule
    accounts for it and it needs a person to look.
    """
    cur.execute("SELECT c.source_id FROM (" + CURRENT_REVISIONS + ") c", (run,))
    valid = {row[0] for row in cur}
    skipped = {item["source_id"]: item["reason"] for item in skipped}
    cur.execute(
        """
        SELECT ss.id,s.kind,p.status,s.current_present,h.commit_id,c.revision,
               EXISTS(SELECT 1 FROM score.native_origin n
                      WHERE n.run_id=c.run_id AND n.partition_key=c.partition_key
                        AND n.source_id=c.source_id AND n.baseline_digest=c.digest),
               ARRAY(SELECT o.revision FROM score.observation o
                     WHERE o.run_id=s.run_id AND o.partition_key=s.partition_key
                       AND o.source_id=s.source_id AND o.ordinal=0
                       AND o.logical_name='current'),
               ARRAY(SELECT t.commit_id FROM score.tombstone t
                     WHERE t.run_id=s.run_id AND t.partition_key=s.partition_key
                       AND t.source_id=s.source_id AND t.logical_name='current'),
               ss.extra->>'exclusion_reason'
        FROM da2_slim.score_source ss
        LEFT JOIN score.source s ON s.run_id=%s AND s.source_id=ss.id
        LEFT JOIN score.partition p ON p.run_id=s.run_id AND p.partition_key=s.partition_key
        LEFT JOIN score.head h ON h.run_id=s.run_id AND h.partition_key=s.partition_key
          AND h.source_id=s.source_id
        LEFT JOIN score.current_seal c ON c.run_id=s.run_id AND c.partition_key=s.partition_key
          AND c.source_id=s.source_id
        WHERE coalesce((ss.extra->>'excluded')::boolean,false)
        ORDER BY ss.id
        """,
        (run,),
    )
    reasons = {}
    for (source_id, kind, status, present, head, seal, superseded, revisions, tombstones,
         recorded) in cur:
        revisions, tombstones = set(revisions or ()), set(tombstones or ())
        active_seal = seal is not None and not superseded
        if source_id in skipped:
            reason = "skipped_" + skipped[source_id]
        elif recorded != MIGRATION_REASON:
            reason = "excluded_for_another_reason"
        elif source_id in valid:
            reason = "repairable"
        elif kind is None:
            reason = "not_in_run"
        elif status != "verified":
            reason = "partition_" + str(status)
        elif not present:
            reason = "current_absent"
        elif kind == "managed":
            if head is None:
                reason = "managed_without_head"
            elif head not in revisions:
                reason = "head_without_current_observation"
            elif head in tombstones:
                reason = "current_deleted"
            elif active_seal:
                reason = "managed_with_active_seal"
            else:
                reason = "unexplained"
        elif kind == "current_only":
            if head is not None:
                reason = "current_only_with_head"
            elif not active_seal:
                reason = "current_only_without_active_seal"
            elif seal not in revisions:
                reason = "seal_without_current_observation"
            elif seal in tombstones:
                reason = "current_deleted"
            else:
                reason = "unexplained"
        else:
            reason = "kind_" + str(kind)
        reasons[source_id] = reason
    return reasons


def survey(conn, run_id, *, only=None, report_path=None):
    """What a repair would do, from one read-only snapshot and without locks."""
    run = str(UUID(str(run_id)))
    report = {"run_id": run, "status": "survey", "applied": False}
    cur = conn.cursor()
    try:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone() != ("on",):
            raise ValueError("survey requires a read-only transaction")
        found = candidates(cur, run, only)
        modes, storage_kinds = Counter(), Counter()
        skipped, details = [], []
        for source_id, old_kind, revision in found:
            state = _state(cur, source_id, lock=False)
            mode, reason = _mode(state)
            if mode is None:
                skipped.append({"source_id": source_id, "reason": reason})
                continue
            modes[mode] += 1
            storage_kinds[old_kind] += 1
            detail = {"source_id": source_id, "mode": mode, "old_kind": old_kind,
                      "revision": revision}
            if mode == "history_only":
                detail["runtime_token"] = state["last_snapshot_key"]
            details.append(detail)
        remaining = _remaining(cur, run, skipped)
        cur.execute("SELECT count(*) FROM da2_slim.score_source WHERE extra->>'current_present'='true'")
        current = cur.fetchone()[0]
        report.update({
            "at": datetime.now(timezone.utc).isoformat(),
            "candidates": len(found),
            "slim_current_sources": current,
            "repairable": {"sources": len(details), "modes": dict(modes),
                           "storage_kinds": dict(storage_kinds)},
            "sources": details[:2000],
            "skipped": skipped[:500],
            "skipped_count": len(skipped),
            "still_excluded": {
                "count": len(remaining), "reasons": dict(Counter(remaining.values())),
                "sources": [{"source_id": sid, "reason": why}
                            for sid, why in sorted(remaining.items())][:2000],
            },
        })
        if only is not None:
            report["requested_without_candidate"] = sorted(set(only) - {row[0] for row in found})
    finally:
        cur.close()
        conn.rollback()
    if report_path is not None:
        slim_migrate._write_report(Path(report_path), report)
    return report


def backfill(conn, run_id, *, apply=False, only=None, report_path=None, log=None):
    run = str(UUID(str(run_id)))
    started = time.monotonic()
    stamp = datetime.now(timezone.utc).isoformat()
    report = {"run_id": run, "applied": False, "status": "running"}
    cur = conn.cursor()
    try:
        cur.execute("SET LOCAL statement_timeout=0; SET LOCAL lock_timeout='30s'")
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK,))
        cur.execute("SELECT count(*) FROM da2_slim.song")
        if not cur.fetchone()[0]:
            raise ValueError("da2_slim is empty; run the migration, not the backfill")
        cur.execute("SELECT 1 FROM score.partition WHERE run_id=%s LIMIT 1", (run,))
        if cur.fetchone() is None:
            raise ValueError("source score run is absent")
        cur.execute("SELECT to_regclass('score.web_song_locks') IS NOT NULL")
        has_locks = cur.fetchone()[0]
        legacy = slim_catalog.legacy_map(cur)
        cur.execute("SELECT id FROM da2_slim.song")
        songs = {row[0] for row in cur}
        charts = slim_catalog.chart_lookup(cur)
        context = slim_migrate.load_context(cur, run)
        slim_migrate.create_work_tables(cur, context["business"])
        cur.execute(
            """CREATE TEMP TABLE slim_backfill_mode(
                   source_id text PRIMARY KEY, mode text NOT NULL
               ) ON COMMIT DROP"""
        )
        found = candidates(cur, run, only)
        report["candidates"] = len(found)
        if only is not None:
            report["requested_without_candidate"] = sorted(set(only) - {row[0] for row in found})
        modes, storage_kinds, kinds = Counter(), Counter(), Counter()
        skipped, unmapped, anomalies, details = [], [], [], []
        score_rows = 0
        if found:
            reader = conn.cursor(name="slim_backfill_current")
            reader.itersize = 16
            reader.execute(slim_migrate.current_query(only_sources=True),
                           (run, [row[0] for row in found]))
            for row in reader:
                source_id, old_kind, revision = row[0], row[2], row[3]
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                            (f"score/{run}/{source_id}",))
                state = _state(cur, source_id)
                mode, reason = _mode(state)
                if mode is None:
                    skipped.append({"source_id": source_id, "reason": reason})
                    continue
                prepared = slim_migrate.prepare_source(row, context)
                if "invalid" in prepared:
                    skipped.append({"source_id": source_id, "reason": prepared["invalid"]})
                    continue
                detail = {"source_id": source_id, "mode": mode, "old_kind": old_kind,
                          "revision": revision}
                if mode == "restore":
                    if state is None:
                        cur.execute(
                            """INSERT INTO da2_slim.score_source(id,kind,region,last_snapshot_key,extra)
                               VALUES (%s,%s,%s,NULL,%s)""",
                            (source_id, prepared["kind"], prepared["region"], Json(prepared["extra"])),
                        )
                    else:
                        cur.execute(
                            "UPDATE da2_slim.score_source SET kind=%s,region=%s,extra=%s WHERE id=%s",
                            (prepared["kind"], prepared["region"], Json(prepared["extra"]), source_id),
                        )
                    written, missing, odd = slim_migrate.store_scores(
                        cur, source_id, prepared["document"],
                        legacy=legacy, songs=songs, charts=charts,
                    )
                    unmapped.extend({"source_id": source_id, **item} for item in missing)
                    anomalies.extend({"source_id": source_id, **item} for item in odd)
                    score_rows += written
                    detail["scores"] = written
                else:
                    detail["runtime_token"] = state["last_snapshot_key"]
                    detail["locked_charts_replaced"] = _locked_differences(
                        cur, source_id, prepared["document"],
                        legacy=legacy, songs=songs, charts=charts, has_locks=has_locks,
                    )
                slim_migrate.register_source(cur, row, prepared, context)
                cur.execute("INSERT INTO slim_backfill_mode VALUES (%s,%s)", (source_id, mode))
                modes[mode] += 1
                storage_kinds[old_kind] += 1
                kinds[prepared["kind"]] += 1
                details.append(detail)
                if log and len(details) % 50 == 0:
                    log({"phase": "sources", "done": len(details), "total": len(found)})
            reader.close()
        cur.execute("SELECT count(*) FROM da2_slim.score_snapshot")
        snapshots_before = cur.fetchone()[0]
        suppressed = slim_migrate.suppress_baselines(cur, run)
        slim_migrate.insert_observation_snapshots(cur, run, ON_CONFLICT)
        slim_migrate.insert_recovered_snapshots(cur, run, ON_CONFLICT)
        slim_migrate.stamp_current_origin(cur, run)
        cur.execute(
            """UPDATE da2_slim.score_snapshot sp
               SET payload=jsonb_set(sp.payload,'{origin,backfill}',
                     jsonb_build_object('reason','superseded-seal','mode',m.mode,'at',%s::text),true)
               FROM slim_migration_source src JOIN slim_backfill_mode m USING(source_id)
               WHERE sp.source_id=src.source_id AND sp.snapshot_key=src.current_snapshot_key""",
            (stamp,),
        )
        cur.execute(
            """UPDATE da2_slim.score_source s SET last_snapshot_key=src.current_snapshot_key
               FROM slim_migration_source src JOIN slim_backfill_mode m USING(source_id)
               WHERE s.id=src.source_id AND m.mode='restore'"""
        )
        daily = slim_migrate.remap_daily_measurements(cur, run)
        cur.execute("SELECT count(*) FROM da2_slim.score_snapshot")
        snapshots = cur.fetchone()[0] - snapshots_before
        # Every restored source must now read as a current with its legacy token.
        cur.execute(
            """SELECT m.source_id FROM slim_backfill_mode m
               JOIN slim_migration_source src USING(source_id)
               LEFT JOIN da2_slim.score_source s ON s.id=m.source_id
               WHERE m.mode='restore' AND NOT coalesce(
                 s.extra->>'current_present'='true' AND NOT (s.extra ? 'excluded')
                 AND s.last_snapshot_key=src.current_snapshot_key
                 AND EXISTS (SELECT 1 FROM da2_slim.score_snapshot sp
                             WHERE sp.source_id=s.id AND sp.snapshot_key=s.last_snapshot_key),false)"""
        )
        broken = [row[0] for row in cur]
        if broken:
            raise ValueError("restored source is not readable: " + ",".join(broken[:20]))
        cur.execute(
            """SELECT m.source_id FROM slim_backfill_mode m
               JOIN slim_migration_source src USING(source_id)
               JOIN da2_slim.score_source s ON s.id=m.source_id
               WHERE m.mode='history_only' AND s.last_snapshot_key=src.current_snapshot_key"""
        )
        if cur.fetchone() is not None:
            raise ValueError("history-only repair replaced a runtime token")
        remaining = _remaining(cur, run, skipped)
        by_reason = Counter(remaining.values())
        report.update({
            "status": "committed" if apply else "rolled_back",
            "applied": bool(apply),
            "at": stamp,
            "repaired": {
                "sources": len(details), "modes": dict(modes), "kinds": dict(kinds),
                "storage_kinds": dict(storage_kinds), "chart_rows": score_rows,
                "snapshots": snapshots, "daily_measurement_updated": daily,
                "history_baseline_suppressed": suppressed,
                "locked_charts_replaced": sum(len(item.get("locked_charts_replaced", ()))
                                              for item in details),
            },
            "sources": details[:2000],
            "skipped": skipped[:500],
            "skipped_count": len(skipped),
            "unmapped_count": len(unmapped),
            "unmapped": unmapped[:500],
            "anomaly_count": len(anomalies),
            "anomalies": anomalies[:200],
            "still_excluded": {
                "count": len(remaining), "reasons": dict(by_reason),
                "unexplained": sorted(sid for sid, why in remaining.items()
                                      if why == "unexplained")[:200],
                "sources": [{"source_id": sid, "reason": why}
                            for sid, why in sorted(remaining.items())][:2000],
            },
            "elapsed_seconds": time.monotonic() - started,
        })
        cur.close()
        if apply:
            conn.commit()
        else:
            conn.rollback()
    except BaseException:
        conn.rollback()
        raise
    if report_path is not None:
        slim_migrate._write_report(Path(report_path), report)
    return report


def restore_locked(conn, run_id, *, apply=False, only=None, report_path=None):
    """Put back locked charts that a re-admitted source lost from its current.

    The old writer carried a locked chart's previous row into every new
    current.  A source that was re-admitted with no previous current lost that
    protection once.  Only a chart that is absent from the live current is
    inserted, from the old current; a locked chart the live current holds
    with other values is reported and left alone.
    """
    run = str(UUID(str(run_id)))
    report = {"run_id": run, "applied": False, "status": "running"}
    columns = ",".join(slim_score.METRICS)
    cur = conn.cursor()
    try:
        cur.execute("SET LOCAL statement_timeout=0; SET LOCAL lock_timeout='30s'")
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK,))
        legacy = slim_catalog.legacy_map(cur)
        cur.execute("SELECT id FROM da2_slim.song")
        songs = {row[0] for row in cur}
        charts = slim_catalog.chart_lookup(cur)
        context = slim_migrate.load_context(cur, run)
        query = """SELECT DISTINCT sp.source_id FROM da2_slim.score_snapshot sp
                   JOIN score.web_song_locks l ON l.run_id=%s AND l.taiko_id=sp.source_id
                     AND l.is_locked=1
                   WHERE sp.snapshot_key LIKE 'legacy-observation:%%:0'
                     AND sp.payload->'origin'->'backfill'->>'mode'='history_only'"""
        args = [run]
        if only is not None:
            query += " AND sp.source_id=ANY(%s)"
            args.append(list(only))
        cur.execute(query + " ORDER BY 1", args)
        found = [row[0] for row in cur.fetchall()]
        restored, different, skipped = [], [], []
        for source_id in found:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                        (f"score/{run}/{source_id}",))
            state = _state(cur, source_id)
            extra = state["extra"] if state else {}
            if (state is None or extra.get("deleted") or extra.get("excluded")
                    or not extra.get("current_present")):
                skipped.append({"source_id": source_id, "reason": "no_live_current"})
                continue
            cur.execute(slim_migrate.current_query(only_sources=True), (run, [source_id]))
            row = cur.fetchone()
            prepared = slim_migrate.prepare_source(row, context) if row else {"invalid": "no_old_current"}
            if "invalid" in prepared:
                skipped.append({"source_id": source_id, "reason": prepared["invalid"]})
                continue
            rows, _, _ = slim_score.project_rows(
                cur, prepared["document"], legacy=legacy, songs=songs, charts=charts
            )
            old = {item[0]: item[1:] for item in rows}
            cur.execute(
                """SELECT DISTINCT song_no,level FROM score.web_song_locks
                   WHERE run_id=%s AND taiko_id=%s AND is_locked=1 ORDER BY 1,2""",
                (run, source_id),
            )
            added = 0
            for song_no, level in cur.fetchall():
                song_id = legacy.get(int(song_no), int(song_no))
                chart_id = charts.get((song_id, int(level), "single"))
                if chart_id is None or chart_id not in old:
                    continue
                *values, extra_row = old[chart_id]
                cur.execute(
                    f"SELECT {columns},extra FROM da2_slim.chart_score"
                    " WHERE source_id=%s AND chart_id=%s",
                    (source_id, chart_id),
                )
                live = cur.fetchone()
                item = {"source_id": source_id, "song_id": song_id, "course": int(level)}
                if live is None:
                    cur.execute(
                        f"INSERT INTO da2_slim.chart_score(source_id,chart_id,{columns},extra)"
                        " VALUES (" + ",".join(["%s"] * (len(values) + 3)) + ")",
                        (source_id, chart_id, *values, Json(extra_row)),
                    )
                    restored.append(item)
                    added += 1
                elif tuple(live[:-1]) != tuple(values) or (live[-1] or {}) != extra_row:
                    different.append(item)
            if added:
                cur.execute(
                    """UPDATE da2_slim.score_snapshot
                       SET payload=jsonb_set(payload,'{origin,backfill,locked_charts_restored}',
                                             to_jsonb(%s::int))
                       WHERE source_id=%s AND snapshot_key=%s""",
                    (added, source_id, slim_migrate.current_snapshot_key(row[3])),
                )
        report.update({
            "at": datetime.now(timezone.utc).isoformat(),
            "sources": len(found),
            "restored": restored, "restored_count": len(restored),
            "kept_different": different, "kept_different_count": len(different),
            "skipped": skipped, "skipped_count": len(skipped),
        })
        cur.close()
        if apply:
            conn.commit()
            report.update({"applied": True, "status": "committed"})
        else:
            conn.rollback()
            report["status"] = "rolled_back"
    except BaseException:
        conn.rollback()
        raise
    if report_path is not None:
        slim_migrate._write_report(Path(report_path), report)
    return report


def rebase_runtime(conn, run_id, *, apply=False, only=None, report_path=None):
    """Join the commits a re-admitted source published to its restored history.

    A source re-admitted while it was excluded had no manifest, so the runtime
    started a new publication chain: sequence 1 on the synthetic adoption
    parent.  With the legacy head back, every consumer that follows a source
    by (sequence, commit) sees a publication that does not descend from the
    one it tracks.  Renumber those commits to follow the legacy head and make
    the first of them its child, which is what the writer would have recorded
    had the source never been excluded.  Commit ids, snapshot keys, the source
    token and score rows do not change.
    """
    from . import repository as slim

    run = str(UUID(str(run_id)))
    report = {"run_id": run, "applied": False, "status": "running"}
    runtime_rows = """FROM da2_slim.score_snapshot WHERE source_id=%s
        AND snapshot_key NOT LIKE 'legacy-%%' AND payload->'origin' ? 'commit_id'"""
    cur = conn.cursor()
    try:
        cur.execute("SET LOCAL statement_timeout=0; SET LOCAL lock_timeout='30s'")
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK,))
        query = """SELECT source_id,snapshot_key,payload->'origin'->>'commit_id',
                          (payload->'origin'->>'sequence')::bigint
                   FROM da2_slim.score_snapshot
                   WHERE snapshot_key LIKE 'legacy-observation:%%:0'
                     AND payload->'origin'->'backfill'->>'mode'='history_only'"""
        args = []
        if only is not None:
            query += " AND source_id=ANY(%s)"
            args.append(list(only))
        cur.execute(query + " ORDER BY 1", args)
        found = cur.fetchall()
        rebased, skipped = [], []
        for source_id, marker, head_commit, head_sequence in found:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                        (f"score/{run}/{source_id}",))
            _state(cur, source_id)
            cur.execute(
                "SELECT DISTINCT payload->'origin'->>'commit_id',"
                " (payload->'origin'->>'sequence')::bigint, payload->'origin'->>'parent' "
                + runtime_rows, (source_id,))
            rows = cur.fetchall()
            commits = {commit: (sequence, parent) for commit, sequence, parent in rows}
            reason = None
            if not rows:
                reason = "no_runtime_commit"
            elif len(commits) != len(rows) or head_commit is None or head_sequence is None \
                    or any(sequence is None for sequence, _ in commits.values()):
                reason = "inconsistent_commits"
            else:
                low = min(sequence for sequence, _ in commits.values())
                roots = [commit for commit, (sequence, _) in commits.items() if sequence == low]
                adoption = sha256(("slim-adopt/" + source_id).encode()).hexdigest()[:32]
                if low > head_sequence and [commits[c][1] for c in roots] == [head_commit]:
                    reason = "already_follows_legacy_head"
                elif low != 1 or len(roots) != 1 or commits[roots[0]][1] != adoption:
                    reason = "not_an_adoption_chain"
            if reason:
                skipped.append({"source_id": source_id, "reason": reason})
                continue
            before = slim.manifest(cur, source_id)
            cur.execute(
                """UPDATE da2_slim.score_snapshot
                   SET payload=jsonb_set(payload,'{origin,sequence}',
                       to_jsonb((payload->'origin'->>'sequence')::bigint+%s))
                   WHERE source_id=%s AND snapshot_key NOT LIKE 'legacy-%%'
                     AND payload->'origin' ? 'commit_id'""",
                (head_sequence, source_id),
            )
            changed = cur.rowcount
            cur.execute(
                """UPDATE da2_slim.score_snapshot
                   SET payload=jsonb_set(payload,'{origin,parent}',to_jsonb(%s::text))
                   WHERE source_id=%s AND snapshot_key NOT LIKE 'legacy-%%'
                     AND payload->'origin'->>'commit_id'=%s""",
                (head_commit, source_id, roots[0]),
            )
            cur.execute(
                """UPDATE da2_slim.score_snapshot
                   SET payload=jsonb_set(payload,'{origin,backfill,runtime_rebased}',%s)
                   WHERE source_id=%s AND snapshot_key=%s""",
                (Json({"offset": head_sequence, "adoption_parent": adoption}), source_id, marker),
            )
            after = slim.manifest(cur, source_id)
            if (after["commitId"], after["lastSnapshotKey"], after["files"]) != \
                    (before["commitId"], before["lastSnapshotKey"], before["files"]) \
                    or after["sequence"] != before["sequence"] + head_sequence:
                raise RuntimeError("runtime rebase changed more than the lineage: " + source_id)
            rebased.append({"source_id": source_id, "legacy_head": head_commit,
                            "legacy_sequence": head_sequence, "commits": len(commits),
                            "snapshots": changed, "sequence": after["sequence"]})
        report.update({
            "at": datetime.now(timezone.utc).isoformat(), "sources": len(found),
            "rebased": rebased, "rebased_count": len(rebased),
            "skipped": skipped, "skipped_count": len(skipped),
        })
        cur.close()
        if apply:
            conn.commit()
            report.update({"applied": True, "status": "committed"})
        else:
            conn.rollback()
            report["status"] = "rolled_back"
    except BaseException:
        conn.rollback()
        raise
    if report_path is not None:
        slim_migrate._write_report(Path(report_path), report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True, help="libpq service name (administrative)")
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--source", action="append",
                        help="limit the repair to this source id (repeatable)")
    parser.add_argument("--apply", action="store_true",
                        help="commit; without it everything is rolled back after the report")
    parser.add_argument("--survey", action="store_true",
                        help="read-only snapshot, no locks: list what a repair would do")
    parser.add_argument("--restore-locked", action="store_true",
                        help="after the repair: re-insert locked charts that a re-admitted"
                             " source's live current no longer holds")
    parser.add_argument("--rebase-runtime", action="store_true",
                        help="after the repair: make the commits a re-admitted source"
                             " published follow its restored legacy head")
    args = parser.parse_args()
    if args.restore_locked and args.rebase_runtime:
        parser.error("choose one of --restore-locked and --rebase-runtime")
    if args.survey and (args.apply or args.restore_locked or args.rebase_runtime):
        parser.error("--survey never writes; it cannot be combined with another mode")
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-backfill",
                            connect_timeout=10)
    try:
        if args.survey:
            report = survey(conn, str(args.run_id), only=args.source, report_path=args.report)
            print(json.dumps({
                "status": report["status"], "candidates": report["candidates"],
                "repairable": report["repairable"], "skipped": report["skipped_count"],
                "still_excluded": report["still_excluded"]["reasons"],
            }, ensure_ascii=False, sort_keys=True))
            return 0
        if args.rebase_runtime:
            report = rebase_runtime(conn, str(args.run_id), apply=args.apply,
                                    only=args.source, report_path=args.report)
            print(json.dumps({
                "status": report["status"], "sources": report["sources"],
                "rebased": report["rebased_count"], "skipped": report["skipped"],
            }, ensure_ascii=False, sort_keys=True))
            return 0
        if args.restore_locked:
            report = restore_locked(conn, str(args.run_id), apply=args.apply,
                                    only=args.source, report_path=args.report)
            print(json.dumps({
                "status": report["status"], "sources": report["sources"],
                "restored": report["restored_count"],
                "kept_different": report["kept_different_count"],
                "skipped": report["skipped_count"],
            }, ensure_ascii=False, sort_keys=True))
            return 0
        report = backfill(
            conn, str(args.run_id), apply=args.apply, only=args.source,
            report_path=args.report,
            log=lambda item: print(json.dumps(item, sort_keys=True), file=sys.stderr, flush=True),
        )
    finally:
        conn.close()
    print(json.dumps({
        "status": report["status"], "candidates": report["candidates"],
        "repaired": report["repaired"], "skipped": report["skipped_count"],
        "unmapped": report["unmapped_count"],
        "still_excluded": report["still_excluded"]["reasons"],
    }, ensure_ascii=False, sort_keys=True))
    reasons = report["still_excluded"]["reasons"]
    if reasons.get("unexplained") or (not args.source and reasons.get("repairable")):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
