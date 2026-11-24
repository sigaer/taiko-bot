from __future__ import annotations
from taiko_bot.offline.paths import root as _runtime_root

from sakura_taiko_core.chart import scoreline_dataset as domain_scoreline_dataset

from sakura_taiko_core.score.scoreline import (
    RATING_CONFIG,
    _RATING_ALIAS_TO_KEY,
    _SORTED_RATING_ALIASES,
    _DIFF_PREFIXES,
    DIFFICULTY_LEVEL_LABELS,
    ScoreLineRequest,
    _safe_int,
    _safe_float,
    _round_up_to_10,
    _normalize_title,
    _normalize_title_aggressive,
    _score_target_map,
    _extract_roll_times,
    _extract_balloons,
    _append_title_index,
    _pick_unique_candidate,
    _scoreline_row_quality,
    _prefer_scoreline_row,
    deduplicate_scoreline_rows,
    compute_roll_hits,
    compute_scoreline_result,
    parse_scoreline_request,
)


import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from taiko_bot.runtime.player.center.duplicate_versions import default_song_id_for_query, group_ids_for_query
from .chart_roll_metadata import resolve_chart_roll_metadata
from .evaluation_roll import compute_rating_roll_breakdown

BASE = Path(str(_runtime_root()))
SCORE_PATH = BASE / "songs" / "song_score.json"
SONG_DATA_PATH = BASE / "songs" / "song_data.json"
ALL_LEVELS_STREAM_PATH = BASE / "songs" / "taiko_goku_all_levels_stream.json"
UNIFIED_PATH = BASE / "songs" / "taiko_goku_onis.json"


def _ensure_scoreline_dataset_current():
    from taiko_bot.catalog.reader import capture
    from taiko_bot.public_catalog_cache import revision
    view=capture()
    return view.revision, revision(SCORE_PATH), revision(ALL_LEVELS_STREAM_PATH)


def rebuild_scoreline_dataset(output_path: Path | None=None) -> Tuple[int, int]:
    output_path = output_path or UNIFIED_PATH
    score_rows = json.loads(SCORE_PATH.read_text(encoding='utf-8'))
    from taiko_bot.catalog.reader import project_song_rows
    song_rows = project_song_rows()
    stream_rows = json.loads(ALL_LEVELS_STREAM_PATH.read_text(encoding='utf-8'))
    if not isinstance(stream_rows, list):
        raise ValueError(f'全难度流式分数线数据不是列表: {ALL_LEVELS_STREAM_PATH}')
    merged, matched_count = domain_scoreline_dataset.build_scoreline_dataset(score_rows, song_rows, stream_rows)
    output_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    _load_scoreline_data.cache_clear()
    _build_chart_index.cache_clear()
    return (len(merged), matched_count)


@lru_cache(maxsize=4)
def _load_scoreline_data(inputs):
    from taiko_bot.catalog.reader import capture,project_song_rows
    if capture().revision != inputs[0]:raise ValueError('Catalog changed during model preparation')
    merged,_=domain_scoreline_dataset.build_scoreline_dataset(
        json.loads(SCORE_PATH.read_text(encoding='utf-8')),project_song_rows(),
        json.loads(ALL_LEVELS_STREAM_PATH.read_text(encoding='utf-8')))
    return merged


def load_scoreline_data(scoreline_path: str | Path | None = None) -> List[Dict[str, Any]]:
    requested_path = Path(scoreline_path) if scoreline_path is not None else UNIFIED_PATH
    if requested_path == UNIFIED_PATH:
        from taiko_bot.catalog.reader import catalog_scope
        with catalog_scope():
            return _load_scoreline_data(_ensure_scoreline_dataset_current())
    return json.loads(requested_path.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _build_chart_index(dataset_mtime_ns: int) -> Tuple[Dict[Tuple[int, int], Dict[str, Any]], Dict[Tuple[str, int], List[Dict[str, Any]]]]:
    return domain_scoreline_dataset.build_chart_index(_load_scoreline_data(dataset_mtime_ns))








if __name__ == "__main__":
    total, matched = rebuild_scoreline_dataset()
    print(f"rebuilt {UNIFIED_PATH} rows={total} matched={matched}")
