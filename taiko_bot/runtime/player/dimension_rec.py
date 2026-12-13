"""Host bindings for the explicit V2 dimension command."""
from dataclasses import dataclass
import re

from sakura_taiko_core.rating.v2 import V2_DIM_COLUMNS
from taiko_application.commands import CommandResult
from taiko_application.commands.recommendation import RecommendationRequest
from taiko_bot.regional_progress import read_catalog
from taiko_bot.dimension_recommendation import EmptyReason, candidates, select, window_for


@dataclass(frozen=True)
class DimensionRequest(RecommendationRequest):
    """A recommendation explicitly requested on a native V2 axis."""


@dataclass(frozen=True)
class OverallRatingRequest(DimensionRequest):
    """A separate V2 total-Rating objective, never a dimension-fit request."""


def empty_message(reason, dimension):
    return '暂时没有适合的练习曲'


def parse_v2(tail):
    parts = tail.split()
    if not parts or parts[0].lower() != 'v2':
        return None
    if len(parts) == 1:
        parts.append('综合')
    limit = parts[2] if len(parts) == 3 else "20"
    overall = len(parts) >= 2 and parts[1].lower() in ('综合', '综合rating', 'rating')
    if (len(parts) not in (2, 3) or (parts[1] not in V2_DIM_COLUMNS and not overall)
            or not re.fullmatch(r"[1-9][0-9]?", limit) or int(limit) > 50):
        usage = "用法：推荐歌曲 v2，或推荐歌曲 v2 维度 [数量]。默认综合，可选体力、手速、爆发、精度、节奏、复合；数量为 1～50，默认 20。"
        return CommandResult("text", usage, delivery="reply")
    if overall:
        return OverallRatingRequest(dimension='综合Rating', limit=int(limit))
    return DimensionRequest(dimension=parts[1], limit=int(limit))


def recommend(records, request, profile, *, shadow_inputs=None):
    if profile == "center":
        from .center.taikob_v2_data import load_v2_snapshot
        from .center.recommendation_support.duplicate_versions import SONG_DATA_PATH
        from .center.recommendation_support.taiko_domain_adapter import identity_inputs
        snapshot = load_v2_snapshot()
        songs = snapshot.song_map
        defaults, _ = identity_inputs()
        regional = read_catalog(SONG_DATA_PATH, "cn")
        available = regional.charts
    else:
        from .client.b30_support.taikob_v2 import _load_v2_song_map
        from .client.recommendation_support import catalog
        songs = _load_v2_song_map()
        defaults, _, _ = catalog.identity_inputs()
        visible = catalog.visibility_inputs()
        regional = read_catalog(catalog.SONG_DATA_PATH, "cn")
        available = {key for key in regional.charts
                     if key[0] in visible}
    if isinstance(request, OverallRatingRequest):
        from sakura_taiko_core.rating.v2 import _calc_full_score_refs_for_snapshot
        from taiko_bot.overall_rating_recommendation import recommend as overall_recommend
        algorithm = f'v2-{profile}-20261010'
        if profile == 'center':
            from .center.taikob_v2 import _calc_full_score_refs_for_snapshot as full_refs
            refs = full_refs(snapshot.revision, tuple(songs.values()))
        else:
            refs = _calc_full_score_refs_for_snapshot('', tuple(songs.values()), profile=algorithm)
        result = overall_recommend(records, songs, available, defaults, algorithm, refs, request.limit)
        if shadow_inputs is not None:
            shadow_inputs.update(songs=songs, defaults=defaults, refs=refs, available=available)
        for row in result.rows:
            row['stars'] = regional.songs[row['song_id']][f"level_{row['level']}"]
        return result
    rows = candidates(records, songs, available, defaults, f"v2-{profile}-20261010", request.dimension)
    return select(rows, request.limit, window_for(request.dimension))
