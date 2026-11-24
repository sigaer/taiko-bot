"""Chart availability from the regional catalog, never rating metadata."""
from __future__ import annotations
import math
from typing import Any

DOWN_SHELF_STATUSES = (1, "1", "已下架")


def is_on_shelf(song: dict[str, Any]) -> bool:
    status = song.get("shelf_status")
    return not isinstance(status, bool) and status in (0, "0")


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
    """CN authority is the intersection of merged and raw positive charts.

    Missing raw authority is unavailable, never a license to use JP-enriched
    merged difficulties. Unknown shelf states are not proof of availability.
    """
    if raw_rows is None:
        return set()
    def keys(rows):
        result = set()
        for row in rows:
            if not isinstance(row, dict) or not is_on_shelf(row):
                continue
            try:
                song_id = int(row.get("id"))
            except (ValueError, TypeError):
                continue
            if song_id > 0:
                result.update((song_id, level) for level in (4, 5) if is_chart_level_available(row, level))
        return result
    return keys(merged_rows) & keys(raw_rows)
