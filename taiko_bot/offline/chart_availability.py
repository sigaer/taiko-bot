from __future__ import annotations
from taiko_bot.offline.paths import root as _runtime_root

from sakura_taiko_core.chart.availability import DOWN_SHELF_STATUSES, is_chart_level_available
from sakura_taiko_core.chart import availability as domain_availability


from pathlib import Path
from taiko_bot.regional_progress import scoped_catalog
from taiko_bot.portfolio.public_materials import read_json


def _load_song_data(path):
    rows = read_json(path)
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Invalid song catalog: {Path(path).name}")
    return rows


def load_on_shelf_song_ids(song_data_path=str(_runtime_root() / 'songs/song_data.json')):
    selected = scoped_catalog(song_data_path)
    if selected is not None:
        return set(selected.songs)
    return domain_availability.on_shelf_song_ids(_load_song_data(song_data_path))


def load_cn_available_chart_keys(song_data_path=str(_runtime_root() / 'songs/song_data.json'), raw_song_data_path=None):
    selected = scoped_catalog(song_data_path)
    if selected is not None:
        return set(selected.charts)
    path=Path(song_data_path)
    merged=_load_song_data(path)
    raw_path=Path(raw_song_data_path) if raw_song_data_path is not None else path.with_name("song_data_raw.json")
    raw=_load_song_data(raw_path)
    return domain_availability.cn_available_chart_keys(merged, raw)
