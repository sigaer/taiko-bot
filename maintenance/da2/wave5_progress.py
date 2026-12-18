"""One-time projection from the frozen public release, never loaded by a request handler."""

import argparse
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if (
        not sys.flags.isolated
        or Path.cwd() != Path("/home/sigaer/taiko")
        or not Path("/etc/taiko-da2/maintenance").exists()
        or not os.statvfs("songs").f_flag & os.ST_RDONLY
    ):
        raise RuntimeError("unexpected catalog source")
    if args.apply:
        project()


def project():
    import json
    from taiko_bot.offline.viewer import SUPPORTED_DANI_VERSIONS, _load_grade_index
    from taiko_bot.regional_progress import ProgressQueries
    from sakura_taiko_core.chart import progress_catalog as query

    catalog = ProgressQueries(lambda: Path.cwd() / "songs/song_data.json").inputs(rating=True, static=True)
    dani = []
    for version in sorted(SUPPORTED_DANI_VERSIONS, reverse=True):
        grades = []
        seen = set()
        for item in _load_grade_index(version).values():
            grade = str(item.get("grade") or "").strip()
            if grade and grade not in seen:
                seen.add(grade)
                grades.append(grade)
        dani.append({"version": str(version), "grades": grades})
    named_path = Path("songs/music_donda_list.json")
    named_payload = json.loads(named_path.read_text(encoding="utf-8")) if named_path.exists() else {}
    pass_keys = sorted(query.available_pass_progress_keys(catalog=catalog), key=float)
    const_keys = sorted(query.available_const_progress_keys(catalog=catalog), key=float)
    star_values = sorted(query.available_star_progress_values(catalog=catalog))
    active_ids = catalog.active_song_ids
    named_pages = {}
    for name, items in named_payload.items():
        count = 0
        for item in items if isinstance(items, list) else []:
            try:
                song_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            if song_id in active_ids:
                count += 1
        named_pages[name] = max(1, (count + 59) // 60)
    payload = {
        "dani": dani,
        "constants": {
            "pass": pass_keys,
            "comprehensive": const_keys,
        },
        "stars": star_values,
        "named": sorted(named_payload.keys()),
        "pages": {
            "pass": {
                key: max(1, (len(query.query_progress_items_by_pass_const(key, catalog=catalog)) + 59) // 60)
                for key in pass_keys
            },
            "comprehensive": {
                key: max(
                    1, (len(query.query_progress_items_by_const(float(key), catalog=catalog)) + 59) // 60
                )
                for key in const_keys
            },
            "star": {
                str(value): max(
                    1, (len(query.query_progress_items_by_star(value, catalog=catalog)) + 59) // 60
                )
                for value in star_values
            },
            "named": named_pages,
        },
    }
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
