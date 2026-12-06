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


def empty_message(reason, dimension):
    return {
        EmptyReason.NO_SCORES: "还没有能计入 V2 的成绩。",
        EmptyReason.NO_REFERENCE: f"从这些成绩还看不出你的{dimension}水平。",
        EmptyReason.NO_MATCH: f"暂时没有{dimension}难度相近的谱面。",
    }[reason]


def parse_v2(tail):
    parts = tail.split()
    if not parts or parts[0].lower() != 'v2':
        return None
    limit = parts[2] if len(parts) == 3 else "20"
    if (len(parts) not in (2, 3) or parts[1] not in V2_DIM_COLUMNS
            or not re.fullmatch(r"[1-9][0-9]?", limit) or int(limit) > 50):
        usage = "用法：推荐歌曲 v2 维度 [数量]。维度可选体力、手速、爆发、精度、节奏、复合，数量为 1～50，默认 20。"
        return CommandResult("text", usage, delivery="reply")
    return DimensionRequest(dimension=parts[1], limit=int(limit))


def recommend(records, request, profile):
    if profile == "center":
        from .center.taikob_v2_data import load_v2_snapshot
        from .center.recommendation_support.duplicate_versions import SONG_DATA_PATH
        from .center.recommendation_support.taiko_domain_adapter import identity_inputs
        songs = load_v2_snapshot().song_map
        defaults, _ = identity_inputs()
        available = read_catalog(SONG_DATA_PATH, "cn").charts
    else:
        from .client.b30_support.taikob_v2 import _load_v2_song_map
        from .client.recommendation_support import catalog
        songs = _load_v2_song_map()
        defaults, _, _ = catalog.identity_inputs()
        visible = catalog.visibility_inputs()
        available = {key for key in read_catalog(catalog.SONG_DATA_PATH, "cn").charts
                     if key[0] in visible}
    rows = candidates(records, songs, available, defaults, f"v2-{profile}-20261010", request.dimension)
    return select(rows, request.limit, window_for(request.dimension))
