"""Read-only consistency checks for the slim migration on an isolated copy."""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from uuid import UUID

import psycopg2

from . import catalog as slim_catalog
from . import legacy
from . import repository as slim


def _rows(value):
    return value if isinstance(value, list) else []


def _row_key(row):
    try:
        song = int(row.get("song_no"))
        level = int(row.get("level"))
    except (TypeError, ValueError):
        return None
    return (song, level, str(row.get("side", "single")).lower())


def _normalize_row(row):
    value = dict(row)
    side = str(value.pop("side", "single")).lower()
    return side, value


def _equivalent(left, right):
    if left == right:
        return True
    if left is None and right is None:
        return True
    return False


def compare_documents(old, new, expected_unmapped):
    roots = {}
    for key in set(old) | set(new):
        if key == "songs":
            continue
        if not _equivalent(old.get(key), new.get(key)):
            roots[key] = {
                "old": old.get(key) if key in old else "<missing>",
                "new": new.get(key) if key in new else "<missing>",
            }
    old_map, new_map = {}, {}
    for row in _rows(old.get("songs")):
        key = _row_key(row)
        if key is not None:
            old_map[key] = row
    for row in _rows(new.get("songs")):
        key = _row_key(row)
        if key is not None:
            new_map[key] = row
    missing = set(old_map) - set(new_map)
    extra = set(new_map) - set(old_map)
    unexpected = [key for key in missing if key not in expected_unmapped]
    field_diffs = Counter()
    examples = []
    for key in sorted(set(old_map) & set(new_map)):
        _, left = _normalize_row(old_map[key])
        _, right = _normalize_row(new_map[key])
        for field in set(left) | set(right):
            lv, rv = left.get(field), right.get(field)
            if _equivalent(lv, rv):
                continue
            if field not in left and rv is None:
                continue
            if field not in right and lv is None:
                continue
            field_diffs[field] += 1
            if len(examples) < 20:
                examples.append({"key": list(key), "field": field,
                                 "old": lv if field in left else "<missing>",
                                 "new": rv if field in right else "<missing>"})
    return {
        "roots": roots,
        "missing_rows": len(missing),
        "expected_unmapped_rows": len(missing) - len(unexpected),
        "unexpected_missing": [list(key) for key in sorted(unexpected)[:100]],
        "extra_rows": [list(key) for key in sorted(extra)[:100]],
        "extra_row_count": len(extra),
        "field_differences": dict(field_diffs),
        "examples": examples,
    }


def compare_catalog(old, new):
    old_by_id = {int(row["id"]): row for row in old}
    new_by_id = {int(row["id"]): row for row in new}
    missing = sorted(set(old_by_id) - set(new_by_id))
    extra = sorted(set(new_by_id) - set(old_by_id))
    fields = Counter()
    examples = []
    for sid in sorted(set(old_by_id) & set(new_by_id)):
        left, right = old_by_id[sid], new_by_id[sid]
        for field in set(left) | set(right):
            lv, rv = left.get(field), right.get(field)
            if field in ("legacy_ids", "ourtaiko_ids", "ourtaiko_difficulties"):
                if field == "ourtaiko_difficulties":
                    lv = sorted(json.dumps(x, sort_keys=True) for x in _rows(lv))
                    rv = sorted(json.dumps(x, sort_keys=True) for x in _rows(rv))
                else:
                    lv, rv = sorted(_rows(lv)), sorted(_rows(rv))
            if lv == rv:
                continue
            if field not in left and rv in (None, [], ""):
                continue
            if field not in right and lv in (None, [], ""):
                continue
            if field not in left and rv is None:
                continue
            if field not in right and lv is None:
                continue
            fields[field] += 1
            if len(examples) < 30:
                examples.append({"id": sid, "field": field,
                                 "old": lv if field in left else "<missing>",
                                 "new": rv if field in right else "<missing>"})
    return {
        "rows": len(old_by_id), "new_rows": len(new_by_id),
        "missing_ids": missing[:20], "extra_ids": extra[:20],
        "field_differences": dict(fields), "examples": examples,
    }


def validate(conn, run_id, *, migration_report=None, progress=None):
    run = str(UUID(str(run_id)))
    started = time.monotonic()
    report = {"run_id": run}
    from da2.score_repo import ScoreRepository
    from taiko_bot.catalog_identity import normalize_score_payload

    with conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone() != ("on",):
            raise ValueError("validation requires a read-only transaction")
        aliases = slim_catalog.legacy_map(cur)
        cur.execute("SELECT legacy_id,current_id FROM catalog.song_alias WHERE run_id=%s", (run,))
        old_aliases = dict(cur.fetchall())
        report["alias_match"] = old_aliases == aliases
        report["alias_count"] = len(aliases)
        expected_unmapped = {}
        if migration_report:
            migration = json.loads(Path(migration_report).read_text(encoding="utf-8"))
            for row in migration.get("unmapped", []):
                try:
                    song_no = int(row.get("song_no"))
                    level = int(row.get("level"))
                except (TypeError, ValueError):
                    continue
                side = str(row.get("side") or "single").lower()
                for number in {song_no, aliases.get(song_no, song_no)}:
                    expected_unmapped.setdefault(str(row.get("source_id")), set()).add(
                        (number, level, side)
                    )
        old_docs = legacy.current_documents(cur, run)
        new_sources = slim.current_sources(cur)
        report["old_sources"] = len(old_docs)
        report["new_sources"] = len(new_sources)
        report["source_ids_equal"] = set(old_docs) == set(new_sources)
        # Sources the runtime served through a superseded seal.  They are the
        # set an administrative connection drops with the runtime predicate,
        # so list any that still lack a slim current.
        superseded = legacy.superseded_seal_sources(cur, run) & set(old_docs)
        report["superseded_seal"] = {
            "old_current": len(superseded),
            "missing_new_current": sorted(superseded - set(new_sources))[:200],
        }
        report["old_only_sources"] = sorted(set(old_docs) - set(new_sources))[:200]
        report["new_only_sources"] = sorted(set(new_sources) - set(old_docs))[:200]
        cur.execute("SELECT DISTINCT source_id FROM score.source")
        old_source_id_set = {row[0] for row in cur}
        old_source_ids = len(old_source_id_set)
        cur.execute("SELECT count(DISTINCT source_id) FROM score.source WHERE current_present")
        old_current_source_ids = cur.fetchone()[0]
        cur.execute("SELECT id FROM da2_slim.score_source")
        new_source_ids = {row[0] for row in cur}
        cur.execute("SELECT count(*) FROM da2_slim.score_source WHERE coalesce((extra->>'excluded')::boolean,false)")
        excluded_sources = cur.fetchone()[0]
        report["source_identities"] = {
            "old_all": old_source_ids, "old_current": old_current_source_ids,
            "new_all": len(new_source_ids), "new_excluded": excluded_sources,
            "missing": sorted(old_source_id_set - new_source_ids)[:50],
            "extra": sorted(new_source_ids - old_source_id_set)[:50],
        }
        current = {
            "compared": 0, "failed": [], "root_differences": Counter(),
            "field_differences": Counter(), "extra_rows": 0,
            "missing_rows": 0, "expected_unmapped_rows": 0,
            "unexpected_missing": [], "example_diffs": [],
        }
        if progress:
            progress({"phase": "current", "total": len(old_docs)})
        for index, source_id in enumerate(sorted(set(old_docs) & set(new_sources)), 1):
            if progress and index % 100 == 0:
                progress({"phase": "current", "done": index, "total": len(old_docs)})
            try:
                old = ScoreRepository.load_current(cur, old_docs[source_id])
                old = normalize_score_payload(old, aliases)
                new = slim.current_document(cur, source_id)
                if old is None or new is None:
                    current["failed"].append({"source_id": source_id, "reason": "missing_document"})
                    continue
                result = compare_documents(old, new, expected_unmapped.get(source_id, set()))
                current["compared"] += 1
                for key in result["roots"]:
                    current["root_differences"][key] += 1
                for key, value in result["field_differences"].items():
                    current["field_differences"][key] += value
                current["missing_rows"] += result["missing_rows"]
                current["expected_unmapped_rows"] += result["expected_unmapped_rows"]
                current["extra_rows"] += result["extra_row_count"]
                if result["unexpected_missing"]:
                    current["unexpected_missing"].extend(
                        [{"source_id": source_id, "row": row} for row in result["unexpected_missing"][:10]]
                    )
                if len(current["example_diffs"]) < 30:
                    for example in result["examples"][:2]:
                        current["example_diffs"].append({"source_id": source_id, **example})
            except Exception as error:
                current["failed"].append({"source_id": source_id, "reason": type(error).__name__,
                                          "message": str(error)})
        report["current"] = current
        # Catalog comparison.
        cur.execute("SELECT attributes FROM catalog.item WHERE run_id=%s AND name='song_data.json' ORDER BY ordinal", (run,))
        old_songs = [row[0] for row in cur]
        cur.execute("SELECT attributes FROM catalog.item WHERE run_id=%s AND name='song_data_raw.json' ORDER BY ordinal", (run,))
        old_raw = [row[0] for row in cur]
        new_songs, new_raw = slim_catalog.catalogue_rows(cur)
        report["catalog_merged"] = compare_catalog(old_songs, new_songs)
        report["catalog_raw"] = compare_catalog(old_raw, new_raw)
        # Snapshot counts and representative history equality.
        cur.execute("SELECT count(*) FROM score.observation WHERE run_id=%s", (run,))
        old_observations_all = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM score.history_snapshot WHERE run_id=%s", (run,))
        old_recovered_all = cur.fetchone()[0]
        migrated_ids = sorted(new_sources)
        cur.execute(
            """SELECT count(*) FROM score.observation o JOIN da2_slim.score_source s
                 ON s.id=o.source_id AND s.extra->>'current_present'='true'
               WHERE o.run_id=%s""", (run,)
        )
        old_observations = cur.fetchone()[0]
        cur.execute(
            """SELECT count(*) FROM score.history_snapshot h JOIN da2_slim.score_source s
                 ON s.id=h.source_id AND s.extra->>'current_present'='true'
               WHERE h.run_id=%s""", (run,)
        )
        old_recovered = cur.fetchone()[0]
        cur.execute(
            """SELECT count(*) FROM score.history_recovery h JOIN da2_slim.score_source s
                 ON s.id=h.source_id AND s.extra->>'current_present'='true'
               WHERE h.run_id=%s""", (run,)
        )
        old_recoveries = cur.fetchone()[0]
        cur.execute(
            """SELECT count(*) FILTER (WHERE payload->'origin'->>'recovered'='true'),
                      count(*) FILTER (WHERE payload->'origin'->>'recovered'<>'true'),
                      count(*) FILTER (WHERE payload->'origin'->>'deleted'='true')
               FROM da2_slim.score_snapshot"""
        )
        recovered, observations, deleted = cur.fetchone()
        report["snapshots"] = {
            "old_observations_all": old_observations_all,
            "old_recovered_all": old_recovered_all,
            "old_observations_migrated": old_observations,
            "old_recovered_migrated": old_recovered,
            "old_recoveries_migrated": old_recoveries,
            "new_recovered": recovered, "new_observations": observations,
            "deleted_markers": deleted,
        }
        cur.execute("SELECT count(*) FROM score.tombstone WHERE run_id=%s", (run,))
        report["snapshots"]["old_tombstones"] = cur.fetchone()[0]
        # Sample recovered history equality.
        cur.execute(
            """SELECT source_id,logical_name,payload FROM score.history_snapshot
               WHERE run_id=%s AND source_id=ANY(%s)
               ORDER BY md5(source_id||logical_name) LIMIT 50""", (run, migrated_ids)
        )
        samples = cur.fetchall()
        recovered_checked = recovered_equal = 0
        for source_id, logical_name, payload in samples:
            cur.execute(
                "SELECT payload->'data' FROM da2_slim.score_snapshot WHERE source_id=%s AND snapshot_key=%s",
                (source_id, "legacy-history:" + logical_name),
            )
            row = cur.fetchone()
            recovered_checked += 1
            if row is not None and row[0] == payload:
                recovered_equal += 1
        report["snapshots"]["recovered_sample_checked"] = recovered_checked
        report["snapshots"]["recovered_sample_equal"] = recovered_equal
        # Sample observation raw equality.
        cur.execute(
            """SELECT o.source_id,o.revision,o.ordinal,convert_from(r.original_bytes,'UTF8')::jsonb
               FROM score.observation o JOIN score.raw_record r
                 USING(run_id,partition_key,source_id,digest)
               WHERE o.run_id=%s AND o.source_id=ANY(%s)
               ORDER BY md5(o.source_id||o.revision||o.ordinal::text) LIMIT 50""",
            (run, migrated_ids),
        )
        obs_samples = cur.fetchall()
        obs_checked = obs_equal = 0
        for source_id, revision, ordinal, data in obs_samples:
            cur.execute(
                "SELECT payload->'data' FROM da2_slim.score_snapshot WHERE source_id=%s AND snapshot_key=%s",
                (source_id, f"legacy-observation:{revision}:{ordinal}"),
            )
            row = cur.fetchone()
            obs_checked += 1
            if row is not None and row[0] == data:
                obs_equal += 1
        report["snapshots"]["observation_sample_checked"] = obs_checked
        report["snapshots"]["observation_sample_equal"] = obs_equal
        # Daily measurements now reference snapshot keys.
        cur.execute(
            """SELECT count(*) FILTER (WHERE payload->'bxx'->>'source' LIKE 'legacy-observation:%%'),
                      count(*)
               FROM score.daily_measurement WHERE run_id=%s""", (run,)
        )
        remapped, total = cur.fetchone()
        report["daily_measurements"] = {"total": total, "remapped": remapped}
        report["elapsed_seconds"] = time.monotonic() - started
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--migration-report", type=Path)
    args = parser.parse_args()
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-validate",
                            connect_timeout=10)
    try:
        report = validate(conn, str(args.run_id), migration_report=args.migration_report,
                          progress=lambda item: print(json.dumps(item), flush=True))
    finally:
        conn.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True),
                           encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps({
        "old_sources": report["old_sources"], "new_sources": report["new_sources"],
        "current_compared": report["current"]["compared"],
        "current_failed": len(report["current"]["failed"]),
        "root_differences": report["current"]["root_differences"],
        "field_differences": report["current"]["field_differences"],
        "catalog_merged": report["catalog_merged"]["field_differences"],
        "catalog_raw": report["catalog_raw"]["field_differences"],
        "snapshots": report["snapshots"],
        "elapsed_seconds": report["elapsed_seconds"],
    }, ensure_ascii=False, default=dict, sort_keys=True))


if __name__ == "__main__":
    main()
