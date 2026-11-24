"""Read the Authority projection; Core does not infer regional release state."""
from __future__ import annotations
import math
from typing import Any

DOWN_SHELF_STATUSES = (1, "1", "已下架")


def is_on_shelf(song: dict[str, Any]) -> bool:
    return song.get('catalog', {}).get('cnRelease') == 'LISTED'


def is_chart_level_available(song: dict[str, Any], level: int) -> bool:
    value = song.get(f"level_{level}")
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return False
    try:
        star = float(value)
    except (ValueError, TypeError):
        return False
    return math.isfinite(star) and star > 0


def on_shelf_song_ids(rows) -> set[int]:
    result = set()
    for row in rows:
        if not isinstance(row, dict) or not is_on_shelf(row):
            continue
        try:
            song_id = int(row.get("id"))
        except (ValueError, TypeError):
            continue
        if song_id > 0:
            result.add(song_id)
    return result


def cn_available_chart_keys(merged_rows, raw_rows=None) -> set[tuple[int, int]]:
    """Legacy call shape retained for hosts; raw metadata has no authority.

    Only centrally precomputed ``cnCurrentPlayable`` is consumed. Missing
    projections fail closed, including positive levels and shelf_status=0.
    """
    result = set()
    for row in merged_rows:
        if not isinstance(row, dict): continue
        try: song_id = int(row['id'])
        except (KeyError,ValueError,TypeError): continue
        result.update((song_id, level) for level in row.get('catalog',{}).get('cnCurrentPlayable',[]) if level in (4,5))
    return result
