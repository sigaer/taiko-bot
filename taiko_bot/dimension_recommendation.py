"""Explicit V2 dimension recommendations at the player's reference performance."""
from dataclasses import dataclass
from enum import Enum
from statistics import median

from sakura_taiko_core.rating.v2 import V2_COL_TO_ATTR, _calculate_v2_from_chart
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records


class EmptyReason(Enum):
    NO_SCORES = "no_scores"
    NO_REFERENCE = "no_reference"
    NO_MATCH = "no_match"


@dataclass(frozen=True)
class RecommendationResult:
    rows: list[dict]
    empty_reason: EmptyReason | None = None


@dataclass(frozen=True)
class Window:
    below: float
    above: float
    overall_above: float


MIDDLE = Window(.05, .03, .03)
WIDE = Window(.10, .05, .05)


def window_for(dimension):
    return MIDDLE if dimension in ("精度", "复合") else WIDE


def candidates(records, songs, available, defaults, profile, dimension, *, results=None):
    attr = V2_COL_TO_ATTR[dimension]

    def identity(key):
        song, level = key
        return defaults.get(song, song), level

    played = set()
    for record in records:
        try:
            played.add(identity((int(record["song_no"]), int(record["level"]))))
        except (TypeError, ValueError, KeyError):
            continue
    if results is None:
        results = compute_all_v2_from_userdata_records(
            records, song_map=songs, default_ids=defaults, profile=profile
        )
    results = sorted(results, key=lambda r: (-getattr(r, attr), r.song_id, r.level))
    top = results[:20]
    if not top:
        return RecommendationResult([], EmptyReason.NO_SCORES)
    reference_acc = median(r.accuracy for r in top)
    reference_bad = median(r.bad_rate for r in top)

    def evaluate(chart):
        return _calculate_v2_from_chart(chart, accuracy_per=reference_acc,
                                        bad_per=reference_bad, profile=profile)

    refs = [evaluate(songs[r.song_id, r.level]) for r in top]
    reference = median(getattr(r, attr) for r in refs)
    overall = median(r.AI_rating for r in refs)
    if reference <= 0 or overall <= 0:
        return RecommendationResult([], EmptyReason.NO_REFERENCE)
    excluded = {identity((r.song_id, r.level)) for r in top}
    actual = {identity((r.song_id, r.level)): r for r in results}
    rows = []
    # Prefer the default playable version when several IDs represent one chart.
    for key in sorted(available, key=lambda k: (identity(k), k != identity(k), k)):
        family = identity(key)
        chart = songs.get(key)
        if key[1] < 3 or chart is None or family in excluded or chart.total_notes <= 0:
            continue
        excluded.add(family)
        result = evaluate(chart)
        indicator = getattr(result, attr)
        prior = actual.get(family)
        if family in played and (prior is None or getattr(prior, attr) >= indicator):
            continue
        deviation = indicator / reference - 1
        headroom = (indicator - getattr(prior, attr)) / reference if prior else 0
        rows.append(dict(song_id=key[0], level=key[1], title=chart.title,
                         is_unplayed=family not in played, accuracy=prior.accuracy if prior else 0,
                         song_indicator=indicator, reference_indicator=reference,
                         indicator_deviation_percent=deviation, overall_ratio=result.AI_rating / overall,
                         recommend_score=abs(deviation) - min(headroom, .05)))
    return RecommendationResult(rows)


def select(pool, limit, window):
    if pool.empty_reason is not None:
        return pool
    eligible = sorted((r for r in pool.rows if -window.below <= r["indicator_deviation_percent"]
                       <= window.above and r["overall_ratio"] <= 1 + window.overall_above),
                      key=lambda r: (r["recommend_score"], r["song_id"], r["level"]))
    if not eligible:
        return RecommendationResult([], EmptyReason.NO_MATCH)
    new = [r for r in eligible if r["is_unplayed"]]
    old = [r for r in eligible if not r["is_unplayed"]]
    take_new = min(len(new), max((limit + 1) // 2, limit - len(old)))
    return RecommendationResult(new[:take_new] + old[:limit - take_new])
