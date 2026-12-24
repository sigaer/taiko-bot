"""Query-only fallback for badge score lines. Never publish inferred data."""

import asyncio

from sakura_taiko_core.score.scoreline import _safe_int
from taiko_bot.offline.catalog_chart_policy import is_double_song
from taiko_bot.offline.catalog_resources import safe_resource
from taiko_bot.offline.paths import CHARTS
from taiko_bot.offline.tja_roll_parser import read_tja_text
from taiko_bot.public_catalog_cache import song_index
from .tja_scoreline import predict_scoreline


def _estimate(song_path, song_id, level):
    song = song_index(song_path).get(song_id)
    if not song or is_double_song(song) or _safe_int(song.get(f'level_{level}')) <= 0:
        return None
    source = song.get('resource_source') or 'ese'
    if source not in ('ese', 'ourtaiko'):
        return None
    path = safe_resource(CHARTS / source, song.get('tja_path'))
    if not path or path.suffix.lower() != '.tja':
        return None
    estimate = predict_scoreline(read_tja_text(str(path)), level)
    counts = song.get('max_combo') or []
    if len(counts) >= level and _safe_int(counts[level - 1]) not in (0, estimate['max_combo']):
        return None
    return dict(estimate, id=song_id, title_jp=song.get('song_name_jp'), title_cn=song.get('song_name'))


async def with_scoreline_fallback(entry, request, song_id, song_path):
    row = entry or {}
    target = _safe_int((row.get('rating_scores') or {}).get(request.rating_key))
    points = _safe_int(row.get('initial_points'))
    notes = _safe_int(row.get('max_combo'))
    if target > 0 and points > 0 and notes > 0:
        return entry, ''

    if _safe_int(row.get('id'), song_id) != song_id:
        return entry, ''

    try:
        predicted = await asyncio.to_thread(_estimate, song_path, song_id, request.level)
    except (OSError, ValueError, ArithmeticError):
        # Missing resources and unsupported charts keep the original response.
        return entry, ''
    if not predicted or (notes > 0 and notes != predicted['max_combo']):
        return entry, ''
    if target > 0:
        # Keep published targets and roll metadata when only note values are missing.
        for key in ('rating_scores', 'goku_score', 'title_jp', 'title_cn', 'roll_times',
                    'roll_total_seconds', 'balloons', 'balloon_hits'):
            if row.get(key) is not None:
                predicted[key] = row[key]
    if points > 0:
        predicted.update(initial_points=points, ok_points=points // 20 * 10)
    return predicted, '\n注：部分数据由 TJA 谱面推算，结果可能不准确。'
