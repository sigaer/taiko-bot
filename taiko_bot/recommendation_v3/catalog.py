"""Capture one public catalog for both arms, with Wahlap owning CN course admission."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from sakura_taiko_core.chart.identity import build_group_maps
from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
from sakura_taiko_core.rating.v2 import _calc_full_score_refs_for_snapshot

from taiko_bot.catalog_identity import identity_map
from taiko_bot.portfolio.cn_shelf import reconciled_stars
from taiko_bot.regional_progress import project_catalog
from taiko_bot.recommendation_pilot.v2_prediction_r18 import digest

PROFILE = 'v2-center-20261010'


def token(key):
    return f'{key[0]}:{key[1]}'


@dataclass(frozen=True)
class Catalog:
    revision: str
    hashes: dict
    songs: dict
    defaults: dict
    aliases: dict
    refs: dict
    available: set
    lines: dict
    charts: dict

    def family(self, key):
        return self.defaults.get(key[0], key[0]), key[1]


def load(root, structure=None):
    files = {name: (Path(root) / name).read_bytes() for name in (
        'song_data.json', 'song_data_raw.json', 'taiko_goku_onis.json', 'constants_id_v2.csv')}
    hashes = {name: sha256(raw).hexdigest() for name, raw in files.items()}
    merged, raw = (json.loads(files[k]) for k in ('song_data.json', 'song_data_raw.json'))
    regional = project_catalog(merged, raw, 'cn')
    stars = reconciled_stars(merged, raw)
    _, groups, _ = build_group_maps(merged)
    defaults = {song: group.default_id for song, group in groups.items()}
    data = parse_v2_dataset_csv(files['constants_id_v2.csv'].decode('utf-8-sig'), loaded_at_monotonic=0)
    refs = _calc_full_score_refs_for_snapshot(data.revision, tuple(data.song_map.values()), PROFILE)
    lines = {}
    duplicates = set()
    for line in json.loads(files["taiko_goku_onis.json"]):
        key = line["id"], line["level"]
        if key in lines:
            duplicates.add(key)
        lines[key] = line
    for key in duplicates:
        del lines[key]
    features = {}
    if structure:
        from taiko_bot.portfolio.catalog_material import read_complete
        header, features = read_complete(Path(structure))
        hashes['structure'] = sha256(Path(structure).read_bytes()).hexdigest()
        hashes['featureVersion'] = header['algorithm']
    charts = {}
    for key in sorted(regional.charts):
        sid, course = key
        cid = f'song:{sid}:course:{course}'
        chart, line = data.song_map.get(key), lines.get(key)
        if (course not in (4, 5) or cid not in stars or not chart or not line
                or line['max_combo'] != chart.total_notes or line['initial_points'] <= 0):
            continue
        item = features.get(cid, {})
        matched = (item.get('notes') == chart.total_notes and item.get('stars') == stars[cid]
                   and re.fullmatch('[0-9a-f]{64}', item.get('sourceHash') or ''))
        charts[key] = dict(id=token(key), stars=stars[cid], constant=chart.main_constant,
                           revision=digest([vars(chart), line]), tjaHash=item['sourceHash'] if matched else None,
                           tjaComplete=bool(matched and item.get('timing') and not item.get('error')),
                           featureVersion=hashes.get('featureVersion'))
    return Catalog(digest(hashes), hashes, data.song_map, defaults, identity_map(merged),
                   refs, regional.charts, lines, charts)
