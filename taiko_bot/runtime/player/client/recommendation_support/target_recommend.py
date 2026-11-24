from __future__ import annotations
from taiko_bot.catalog.reader import project_song_rows
from taiko_bot.catalog.availability import load_recommendation_chart_keys


from . import catalog as _domain
from taiko_bot.offline.chart_availability import load_cn_available_chart_keys
from sakura_taiko_core.recommendation.catalog_inputs import candidate_charts

from sakura_taiko_core.recommendation import client as _target, client_selection as _selection

import json

from functools import lru_cache

from typing import Any, Dict, List

from taiko_bot.settings import get_settings


from .score_calculator import compute_all_from_userdata_records, load_rating_config

ROOT_DIR = get_settings().root_dir

SCORELINE_PATH = ROOT_DIR / "songs" / "taiko_goku_onis.json"

RATING_PATH = ROOT_DIR / "songs" / "rating_structured_with_ids.json"

SONG_DATA_PATH = ROOT_DIR / "songs" / "song_data.json"

target_recommendation_displays = _target.target_recommendation_displays

parse_target_recommendation_request = _target.parse_target_recommendation_request


_userdata_records = _selection._userdata_records

def _load_song_rows() -> List[Dict[str, Any]]:
    payload = project_song_rows()
    return payload if isinstance(payload, list) else []

def _build_song_maps():
    return _selection.build_song_maps(_load_song_rows())

def _load_scoreline_rows() -> List[Dict[str, Any]]:
    from taiko_bot.public_catalog_cache import load_public_json
    payload = load_public_json(SCORELINE_PATH)
    return payload if isinstance(payload, list) else []

def _load_rating_lookup():
    from taiko_bot.public_catalog_cache import load_public_json
    return _selection.build_rating_lookup(load_public_json(RATING_PATH))

def _build_best_entry_map(records):
    _, by_id, by_title = _domain.identity_inputs()
    return _selection.build_best_entry_map(records, groups_by_id=by_id, groups_by_title=by_title)

def _build_user_profile(records):
    return _target.build_user_profile(compute_all_from_userdata_records(records, json_path=RATING_PATH))

def compute_target_recommendations_from_userdata(userdata, target_key, *, star_filter=None):
    records = _userdata_records(userdata)
    if not records:
        return _selection.select_target_recommendations(userdata, target_key, star_filter=star_filter,
            user_profile={}, best_map={}, song_maps=({}, {}), rating_lookup=({}, {}, []),
            scoreline_rows=[], groups_by_id={}, groups_by_title={})
    _, by_id, by_title = _domain.identity_inputs()
    available = load_recommendation_chart_keys(SONG_DATA_PATH, profile='target')
    charts = candidate_charts(_load_scoreline_rows(), cn_available_keys=available, on_shelf_ids=None, groups_by_id=by_id, groups_by_title=by_title)
    return _selection.select_target_recommendations(userdata, target_key, star_filter=star_filter,
        user_profile=_build_user_profile(records), best_map=_build_best_entry_map(records),
        song_maps=_build_song_maps(), rating_lookup=_load_rating_lookup(), scoreline_rows=charts,
        groups_by_id=by_id, groups_by_title=by_title)
