"""V2 old-chart improvement scenarios, evaluated against the real weighted Top20.

Targets are practice increments, not estimates of a player's success probability.
No recommendation lifecycle, score records or shared portfolio state is written.
"""
from dataclasses import dataclass
from math import ceil, isfinite

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from sakura_taiko_core.rating.v2 import (
    _calculate_v2_from_chart, aggregate_topN_value_v2,
)
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records

from .dimension_recommendation import EmptyReason

ACCURACY_STEPS = (.005, .01, .02)
GAIN_EPSILON = 1e-10


@dataclass(frozen=True)
class OverallRatingResult:
    rows: list[dict]
    current_rating: float
    empty_reason: EmptyReason | None = None


def target_performance(current, notes, step):
    """Round accuracy upward to an achievable half-note, reducing OKs first.

    Remaining error units are 2 * misses + OKs. This also produces a physically
    consistent miss rate when a target requires reducing the old miss count.
    """
    target = min(1., current.accuracy + step)
    half_notes = min(2 * notes, ceil(target * 2 * notes - 1e-9))
    error_units = 2 * notes - half_notes
    misses = min(max(0, round(current.bad_rate * notes)), error_units // 2)
    oks = error_units - 2 * misses
    return dict(target_accuracy=half_notes / (2 * notes), target_bad_rate=misses / notes,
                target_good=notes - misses - oks, target_ok=oks, target_miss=misses)


def recommend(records, songs, available, defaults, profile, full_score_refs, limit=20):
    if not 1 <= limit <= 50:
        raise ValueError('Recommendation count must be between 1 and 50')
    results = compute_all_v2_from_userdata_records(
        records, song_map=songs, default_ids=defaults, profile=profile)

    def identity(key):
        return _get_recommend_identity_key(*key, defaults)

    def aggregate(values):
        return aggregate_topN_value_v2(values, 'AI_rating', 20, full_score_refs=full_score_refs)

    baseline = aggregate(results)
    if not results:
        return OverallRatingResult([], baseline, EmptyReason.NO_SCORES)
    actual = {identity((r.song_id, r.level)): r for r in results}
    # After replacing any one chart, only the former Top21 can supply Top20.
    # Core still owns the complete weighted aggregation and high-rating branch.
    top = sorted(results, key=lambda r: (-r.AI_rating, r.song_id, r.level))[:21]
    top_ids = [identity((r.song_id, r.level)) for r in top]
    best20 = top[:20]
    members = set(top_ids[:20])
    cutoff = top[19].AI_rating if len(top) >= 20 else None
    offered, rows = set(), []
    for key in sorted(available, key=lambda k: (identity(k), k[0] != defaults.get(k[0], k[0]), k)):
        family = identity(key)
        chart, prior = songs.get(key), actual.get(family)
        if (key[1] not in (4, 5) or chart is None or chart.total_notes <= 0 or prior is None
                or family in offered or not .75 <= prior.accuracy < 1):
            continue
        offered.add(family)
        outside = family not in members
        others = best20 if outside else [r for ident, r in zip(top_ids, top) if ident != family]
        for tier, step in enumerate(ACCURACY_STEPS):
            goal = target_performance(prior, chart.total_notes, step)
            target = _calculate_v2_from_chart(chart, accuracy_per=goal['target_accuracy'],
                bad_per=goal['target_bad_rate'], profile=profile)
            # An outside chart must beat #20 to change either weighted sum.
            # Still evaluate the next accuracy step when this one misses.
            if outside and cutoff is not None and target.AI_rating <= cutoff:
                continue
            after = aggregate([*others, target])
            gain = after - baseline
            if not isfinite(gain) or gain <= GAIN_EPSILON:
                continue
            rows.append(dict(song_id=key[0], level=key[1], title=chart.title,
                accuracy=prior.accuracy, current_song_rating=prior.AI_rating,
                target_song_rating=target.AI_rating, current_rating=baseline,
                target_rating=after, rating_gain=gain, accuracy_step=step, tier=tier,
                is_unplayed=False, **goal))
            break
    rows.sort(key=lambda r: (r['tier'], -r['rating_gain'], r['song_id'], r['level']))
    return OverallRatingResult(rows[:limit], baseline, None if rows else EmptyReason.NO_MATCH)
