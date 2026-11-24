from __future__ import annotations


from sakura_taiko_core.chart import progress_catalog as _progress

import json

from functools import lru_cache

from typing import Any, Dict, List, Set

from taiko_bot.settings import get_settings
from taiko_bot.progress_visibility import is_progress_song_available

from ..recommendation_support.song_visibility import is_song_publicly_visible

BASE = get_settings().root_dir

SONG_DATA_PATH = BASE / "songs" / "song_data.json"

RATING_PATH = BASE / "songs" / "rating_structured_with_ids.json"

STATIC_PROGRESS_PATH = BASE / "songs" / "song_difficulty.json"

def load_song_index() -> Dict[int, Dict[str, Any]]:
    from taiko_bot.catalog.reader import song_index
    return song_index()

def is_song_on_shelf(song: Dict[str, Any]) -> bool:
    """与 score_calculator / 曲库其它模块保持一致的对外可见判定。"""
    return is_song_publicly_visible(song) and is_progress_song_available(song)

def load_active_song_ids() -> Set[int]:
    from taiko_bot.catalog.reader import capture
    return capture().song_ids()

def _load_rating_entries() -> List[Dict[str, Any]]:
    from taiko_bot.public_catalog_cache import load_public_json
    payload = load_public_json(RATING_PATH)
    songs = payload.get("songs") or {}
    if isinstance(songs, dict):
        return list(songs.values())
    if isinstance(songs, list):
        return songs
    return []

def _load_static_progress_map() -> Dict[str, List[int]]:
    from taiko_bot.public_catalog_cache import load_public_json
    payload = load_public_json(STATIC_PROGRESS_PATH)
    if not isinstance(payload, dict):
        return {}
    result: Dict[str, List[int]] = {}
    for key, raw_items in payload.items():
        if not isinstance(raw_items, list):
            continue
        result[str(key)] = raw_items
    return result

def query_progress_items_by_pass_const(progress_key):
    return _progress.query_progress_items_by_pass_const(progress_key, catalog=_domain_catalog(static=True))

def query_progress_items_by_const(const_value):
    return _progress.query_progress_items_by_const(const_value, catalog=_domain_catalog(rating=True))

def query_progress_items_by_star(star_value):
    return _progress.query_progress_items_by_star(star_value, catalog=_domain_catalog())

def _domain_catalog(*, rating=False, static=False):
    return _progress.ProgressCatalogInputs(song_index=load_song_index(),
        active_song_ids=load_active_song_ids(), rating_entries=_load_rating_entries() if rating else [],
        static_progress_map=_load_static_progress_map() if static else {}, profile="progress-client-20261010")


def available_pass_progress_keys():
    return _progress.available_pass_progress_keys(catalog=_domain_catalog(static=True))


def available_const_progress_keys():
    return _progress.available_const_progress_keys(catalog=_domain_catalog(rating=True))


def available_star_progress_values():
    return _progress.available_star_progress_values(catalog=_domain_catalog())
