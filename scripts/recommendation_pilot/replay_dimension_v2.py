"""Read a deterministic cohort of full historical snapshots. Emit aggregates and public chart titles."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from sakura_taiko_core.chart import availability, identity
from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
from sakura_taiko_core.recommendation import candidates as baseline
from taiko_bot.regional_progress import project_catalog
from taiko_bot.dimension_recommendation import MIDDLE, WIDE, Window, candidates, select, window_for

AXES = {"体力": "stamina", "手速": "speed", "爆发": None, "精度": "accuracy_power",
        "节奏": "rhythm", "复合": "complex"}
WINDOWS = {"tight": Window(.02, .01, .01), "middle": MIDDLE,
           "wide": WIDE}


def cohort(root, count):
    ordered = sorted((p for p in root.iterdir() if p.name.isdecimal() and p.is_dir()),
                     key=lambda p: hashlib.sha256(("dim-rec-1:" + p.name).encode()).digest())
    for directory in ordered:
        for path in sorted(directory.glob('data_*.json')):
            blob = path.read_bytes()
            payload = json.loads(blob)
            if payload.get('_meta', {}).get('full') and payload.get('songs'):
                yield payload['songs'], hashlib.sha256(blob).digest()
                count -= 1
                break
        if count == 0:
            return
    raise ValueError("Insufficient full snapshots")


def run(root, count, skip=0):
    songs = root / "songs"
    raw = json.loads((songs / 'song_data_raw.json').read_bytes())
    merged = json.loads((songs / 'song_data.json').read_bytes())
    available = availability.cn_available_chart_keys(merged, raw)
    v2_available = project_catalog(merged, raw, "cn").charts
    _, groups, _ = identity.build_group_maps(merged)
    defaults = {song: group.default_id for song, group in groups.items()}
    csv = (songs / 'constants_id_v2.csv').read_bytes()
    dataset = parse_v2_dataset_csv(csv.decode('utf-8-sig'), loaded_at_monotonic=0)
    cfg = json.loads((songs / 'rating_structured_with_ids.json').read_bytes())
    summary = defaultdict(lambda: defaultdict(Counter))
    examples = {}
    digest = hashlib.sha256()

    def record(policy, axis, rows):
        total = summary[policy][axis]
        total['rows'] += len(rows)
        total['new'] += sum(r['is_unplayed'] for r in rows)
        total['full_lists'] += len(rows) == 20
        total['empty_lists'] += not rows

    for index, (records, fingerprint) in enumerate(cohort(root / 'userdata', skip + count)):
        if index < skip:
            continue
        digest.update(fingerprint)
        stats, catalog, table = baseline.build_all_stats_from_records(records, cfg, default_ids=defaults)
        for axis, old_key in AXES.items():
            if old_key:
                old = baseline.recommend_songs(stats, catalog, table, old_key, 20,
                                               default_ids=defaults, cn_available_chart_keys=available)
                record('v1', axis, old)
            pool = candidates(records, dataset.song_map, v2_available, defaults, "v2-center-20261010", axis)
            for name, window in {**WINDOWS, "selected": window_for(axis)}.items():
                rows = select(pool, 20, window).rows
                record(name, axis, rows)
                sample = examples.setdefault(name, {}).setdefault(axis, {})
                for row in rows:
                    kind = '新' if row['is_unplayed'] else '旧'
                    sample.setdefault(kind, [row['title'], row['level']])
    return dict(players=count, skipped=skip, input_hash=digest.hexdigest(), catalog=dataset.revision,
                summary=summary, examples=examples)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('root', type=Path)
    cli.add_argument('--count', type=int, default=16)
    cli.add_argument('--skip', type=int, default=0)
    args = cli.parse_args()
    print(json.dumps(run(args.root, args.count, args.skip), ensure_ascii=False, indent=2))
