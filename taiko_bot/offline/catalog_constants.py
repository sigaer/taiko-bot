"""Fill missing V2 constants using the Viewer's pinned OurTaiko calculator.

No recalibration or star-to-constant approximation. Each single-player chart
must match catalog difficulty and, where known, its existing note count.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
from taiko_bot.offline.paths import ESE
import shutil

from .catalog_resources import safe_resource, single_levels
from .ourtaiko_catalog import atomic_json, positive_id
from .paths import root
from .catalog_chart_policy import is_double_song, normalize_courses

FIELDS = ("id", "title", "difficulty", "totalNotes", "sub_constant_1", "main_constant", "sub_constant_2", "stamina", "handspeed", "burst", "complex", "rhythm")
DIFFICULTIES = {"hard": 3, "oni": 4, "edit": 5}


def fill_missing_note_counts(song, charts, levels):
    """Fill verified single-chart gaps in both maintained and imported songs."""
    combos = list(song.get("max_combo") or ["-"] * 5)
    for chart in charts:
        course = chart.get("course")
        index = {"easy": 1, "normal": 2, **DIFFICULTIES}.get(course.removesuffix("_single") if isinstance(course, str) else "")
        if index and chart.get("branch") in ("master", "unbranched") and levels.get(index) == positive_id(song.get(f"level_{index}")) and not positive_id(combos[index-1]):
            combos[index-1] = chart["totalNotes"]
    song["max_combo"] = combos


def compute_constants(catalog, *, calculator, tja_root, runtime_root, payload, existing_rows, mapping, limit=0):
    """Compute from the supplied catalog and rows independently of their storage."""
    spec = importlib.util.spec_from_file_location("catalog_pinned_calculator", calculator)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    constants, provenance = payload["constants"], payload["provenance"]
    attempts = payload.setdefault("attempts", {})
    retry_ids = {str(issue["id"]) for issue in payload.get("issues", [])
                 if issue.get("reason") not in ("missing_or_mismatched_single_course", "note_count_mismatch")}
    by_id = {int(song['id']): song for song in catalog}
    retained_rows = []
    for row in existing_rows:
        sid, difficulty = int(row['id']), row['difficulty']
        song, index = by_id.get(sid), DIFFICULTIES.get(difficulty)
        notes = (song.get('max_combo') or [None]*5)[index-1] if song and index else None
        if song and not is_double_song(song) and index and type(notes) is int and notes > 0 and float(row['totalNotes']) != notes:
            constants.get(str(sid), {}).pop(difficulty, None)
            provenance.get(str(sid), {}).get('charts', {}).pop(difficulty, None)
            attempts.pop(str(sid), None)
        else:
            retained_rows.append(row)
    existing_rows = retained_rows
    existing = {(int(r["id"]), r["difficulty"]) for r in existing_rows}
    from da2.runtime import run_id
    options = {}
    if run_id():
        from da2.models import rating
        options["calibration"] = rating()
        module.verify_calibration(options["calibration"])
        calibration = options["calibration"]["digest"]
    else:
        calibration = hashlib.sha256((calculator.parent / "Constants/cached_computing_parameters.json").read_bytes()).hexdigest()
    processed = generated = 0
    processed_ids = set()
    issues = []
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is required for the pinned TJA analyzer")
    local_candidates = local_indexes = None
    for song in catalog:
        if is_double_song(song):
            continue
        sid = str(song["id"])
        wanted = {d: i for d, i in DIFFICULTIES.items() if positive_id(song.get(f"level_{i}")) and (int(sid), d) not in existing}
        from .catalog_downloads import catalog_resource_root
        source_root = catalog_resource_root(song, tja_root, runtime_root=runtime_root)
        path = safe_resource(source_root, song.get("tja_path"))
        if wanted and path is None and song.get("resource_source") != "ourtaiko":
            path = safe_resource(tja_root, mapping.get(sid))
            if path is None:
                from . import merge_index
                if local_candidates is None:
                    local_candidates = []
                    for candidate_path in merge_index.find_tja_files(str(tja_root)):
                        try:
                            local_candidates.append(merge_index.build_candidate_summary(candidate_path, tja_root))
                        except Exception:
                            continue
                    local_indexes = merge_index.build_candidate_indexes(local_candidates)
                candidate, decision = merge_index.select_candidate(song, local_candidates, *local_indexes, tja_root)
                if candidate is not None:
                    exact, normalized, base = merge_index.build_song_keys(song)
                    if (decision.get("reason") == "manual_override" or exact & candidate.exact_aliases
                            or normalized & candidate.normalized_aliases or base & candidate.base_normalized_titles):
                        path = Path(candidate.path)
        if not wanted or path is None:
            continue
        relative_path = path.relative_to(source_root.resolve()).as_posix()
        data = path.read_bytes()
        signature = hashlib.sha256(data + calibration.encode() + json.dumps({d: [song.get(f"level_{i}"), (song.get("max_combo") or [None]*5)[i-1]] for d,i in wanted.items()}, sort_keys=True).encode()).hexdigest()
        if attempts.get(sid) == signature and sid not in retry_ids:
            continue
        if limit and processed >= limit:
            break
        processed += 1
        processed_ids.add(int(sid))
        try:
            from .tja_roll_parser import read_tja_text
            text = read_tja_text(str(path))
            levels = single_levels(text)
            # Wiki may reassess stars without altering notes; identity is also
            # checked against the calculator's master-branch note count below.
            from .catalog_chart_policy import single_profiles
            for index, chart in single_profiles(text).items():
                if song.get('tja_path') and (song.get('max_combo') or [None]*5)[index-1] == chart['notes']:
                    levels[index] = positive_id(song.get(f'level_{index}'))
            result = module.calculate(normalize_courses(text).encode('utf-8'), node, **options)
            charts = result.get("charts", [])
            source = provenance.setdefault(sid, {"tjaPath": relative_path, "tjaSha256": hashlib.sha256(data).hexdigest(), "charts": {}})
            accepted = False
            for difficulty, index in wanted.items():
                candidates = [c for c in charts if c.get("course") in (difficulty, difficulty + "_single") and c.get("branch") in ("master", "unbranched") and "constants" in c]
                candidates.sort(key=lambda c: c["branch"] != "master")
                if not candidates or levels.get(index) != positive_id(song.get(f"level_{index}")):
                    issues.append({"id": int(sid), "difficulty": difficulty, "reason": "missing_or_mismatched_single_course"})
                    continue
                chart = candidates[0]
                values = {"totalNotes": chart["totalNotes"], **chart["constants"]}
                combo = positive_id((song.get("max_combo") or [None]*5)[index - 1])
                if combo and combo != values["totalNotes"]:
                    issues.append({"id": int(sid), "difficulty": difficulty, "reason": "note_count_mismatch"})
                    continue
                if any(not isinstance(values.get(k), (int, float)) or not math.isfinite(values[k]) for k in FIELDS[3:]):
                    raise ValueError("invalid_constants")
                constants.setdefault(sid, {})[difficulty] = values
                source["charts"][difficulty] = {"course": chart["course"], "branch": chart["branch"], "catalogNotes": values["totalNotes"], "catalogLevel": levels[index]}
                existing_rows.append({"id": sid, "title": song.get("song_name_jp") or song["song_name"], "difficulty": difficulty, **values})
                existing.add((int(sid), difficulty))
                generated += 1
                accepted = True
            if accepted:
                song["tja_path"] = relative_path
            # Only fill empty note counts. Existing catalog values stay intact.
            fill_missing_note_counts(song, charts, levels)
            attempts[sid] = signature
        except Exception as exc:
            issues.append({"id": int(sid), "reason": str(exc)[:120] or type(exc).__name__})
            # A timeout or unavailable runtime is retryable on the next daily
            # run; only completed chart-identity checks may suppress a retry.
            attempts.pop(sid, None)
        if processed % 25 == 0:
            print(f"Calculated {processed} songs, added {generated} charts", flush=True)
    issues = [issue for issue in payload.get("issues", []) if issue["id"] not in processed_ids] + issues
    payload.update({"schemaVersion": 1, "generatedAt": datetime.now(timezone.utc).isoformat(), "calibrationSha256": calibration, "issues": issues})
    # CSV consumers and Viewer supplements carry the same constants. Keep the
    # original rows (including hand-maintained values) in their original order.
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(existing_rows)
    return buffer.getvalue(), {"processedSongs": processed, "addedCharts": generated, "issues": len(issues)}


def fill_constants(catalog, *, output, csv_path, calculator, tja_root, limit=0):
    payload = json.loads(output.read_text()) if output.exists() else {"constants": {}, "provenance": {}, "attempts": {}}
    existing_rows = list(csv.DictReader(csv_path.open(encoding="utf-8-sig", newline=""))) if csv_path.exists() else []
    mapping_path = output.parent / "song_id2tjapath.json"
    mapping = json.loads(mapping_path.read_text()) if mapping_path.is_file() else {}
    data, report = compute_constants(
        catalog, calculator=calculator, tja_root=tja_root, runtime_root=output.parent.parent,
        payload=payload, existing_rows=existing_rows, mapping=mapping, limit=limit,
    )
    atomic_json(output, payload)
    import os, tempfile
    fd, temporary = tempfile.mkstemp(prefix=".catalog-constants-", dir=csv_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o644)
        os.replace(temporary, csv_path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=root())
    parser.add_argument("--calculator", type=Path, default=Path("/home/sigaer/taiko/taiko-forum/taiko_viewer/.tja-runtime/calculate.py"))
    parser.add_argument("--tja-root", type=Path, default=ESE)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    path = args.root / "songs/song_data.json"
    catalog = json.loads(path.read_text())
    result = fill_constants(catalog, output=args.root / "songs/catalog_constants.json", csv_path=args.root / "songs/constants_id_v2.csv", calculator=args.calculator, tja_root=args.tja_root, limit=args.limit)
    atomic_json(path, catalog)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
