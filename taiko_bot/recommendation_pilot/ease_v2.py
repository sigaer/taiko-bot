"""V2 pilot: the charts whose next +0.01 of overall Rating is easiest for this player.

Every row is a practice scenario worth the same small gain, so the order compares
ease alone. The limits come from the player's own results and are not success
probabilities. When fewer than FILL_TO charts stay within the six-dimension
reach, the ones that pass it by the least fill the list. The production ranking
in overall_rating_recommendation is the unchanged control and is never called
or modified here.
"""
from dataclasses import dataclass, field
from math import ceil, floor
from statistics import fmean, median

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from sakura_taiko_core.rating.v2 import (
    V2_COL_TO_ATTR, V2_DIM_COLUMNS, _calculate_v2_from_chart, aggregate_topN_value_v2,
)
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records

GAIN = .01            # overall Rating every scenario must add
STRETCH = .02         # a goal is at most this far above the personal best
ERROR_SHARE = .5      # and removes at most this share of the remaining errors
CONSTANT_BAND = .3    # comparable results: main constant within this distance
COMPARABLE = 5        # comparable results needed before their median counts
REACH_RANK = 9        # a dimension is within reach up to the ninth-best result
LEVELS = (3, 4, 5)    # Hard, Oni and Ura: every course the V2 Rating counts
FILL_TO = 20          # candidates wanted; charts just past that reach fill a shorter list

# Why a chart on offer is left out, in the order the checks run.
NO_VALID_RESULT = 'no_valid_result'   # played, but no result the V2 rules accept
NO_GAIN = 'no_gain'                   # even 100% adds less than GAIN
NO_COMPARABLE = 'no_comparable'       # unplayed, too few results near its constant
ACCURACY = 'accuracy'                 # needs more accuracy than shown ability
DIMENSION = 'dimension'               # one of the six demands is beyond reach, and not needed as fill


@dataclass(frozen=True)
class EaseResult:
    rows: list[dict]
    current_rating: float
    eligible: int = 0     # candidates before the count cut, fill included
    excluded: dict = field(default_factory=dict)
    filled: int = 0       # of those, the ones past the six-dimension reach


def offered(regional):
    """Candidates: the CN shelf's Oni and Ura charts, and the Hard chart of each of its songs.

    The shelf list itself stays Oni and Ura, as the control and the progress commands read it.
    """
    return set(regional.charts) | {(song_id, 3) for song_id, song in regional.songs.items()
                                   if song.get('level_3') not in (None, '-')}


def ability_accuracy(best, comparable):
    """The accuracy this player has shown they can approach on one chart.

    A personal best can be stretched a little; results on charts of the same
    constant may show that an old, weak personal best understates the player.
    """
    limits = []
    if best is not None:
        limits.append(best + min(STRETCH, ERROR_SHARE * (1 - best)))
    if len(comparable) >= COMPARABLE:
        limits.append(median(comparable))
    return max(limits) if limits else None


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
        return EaseResult([], baseline)
    actual = {identity((r.song_id, r.level)): r for r in results}
    played = set()
    for record in records:
        try:
            played.add(identity((int(record['song_no']), int(record['level']))))
        except (TypeError, ValueError, KeyError):
            continue
    top = sorted(results, key=lambda r: (-r.AI_rating, r.song_id, r.level))[:21]
    top_ids = [identity((r.song_id, r.level)) for r in top]
    best20 = top[:20]
    members = set(top_ids[:20])
    cutoff = top[19].AI_rating if len(top) >= 20 else None
    usual_bad = median(r.bad_rate for r in best20)
    reach = {}
    for name in V2_DIM_COLUMNS:
        values = sorted((getattr(r, V2_COL_TO_ATTR[name]) for r in results), reverse=True)
        reach[name] = values[min(REACH_RANK, len(values)) - 1]
    shown = [(songs[r.song_id, r.level].main_constant, r.accuracy, identity((r.song_id, r.level)))
             for r in results if r.level in LEVELS]

    excluded = dict.fromkeys((NO_VALID_RESULT, NO_GAIN, NO_COMPARABLE, ACCURACY, DIMENSION), 0)
    offered, rows, beyond = set(), [], []
    for key in sorted(available, key=lambda k: (identity(k), k[0] != defaults.get(k[0], k[0]), k)):
        family = identity(key)
        chart = songs.get(key)
        if key[1] not in LEVELS or chart is None or chart.total_notes <= 0 or family in offered:
            continue
        offered.add(family)
        prior = actual.get(family)
        if prior is None and family in played:
            excluded[NO_VALID_RESULT] += 1
            continue
        if prior is not None and prior.accuracy >= 1:
            continue
        notes = chart.total_notes
        full = 2 * notes
        if prior is None:
            low, misses = ceil(.75 * full), max(0, round(usual_bad * notes))
        else:
            low, misses = floor(prior.accuracy * full + 1e-9) + 1, max(0, round(prior.bad_rate * notes))
        outside = family not in members
        others = best20 if outside else [r for ident, r in zip(top_ids, top) if ident != family]

        def scenario(half_notes):
            # Same judgment rule as the control: fewer OKs first, then fewer misses.
            kept = min(misses, (full - half_notes) // 2)
            return _calculate_v2_from_chart(chart, accuracy_per=half_notes / full,
                                            bad_per=kept / notes, profile=profile)

        def gain(half_notes):
            target = scenario(half_notes)
            if outside and cutoff is not None and target.AI_rating <= cutoff:
                return 0.
            return aggregate([*others, target]) - baseline

        if low > full or gain(full) < GAIN:
            excluded[NO_GAIN] += 1
            continue
        ability = ability_accuracy(
            prior.accuracy if prior is not None else None,
            [accuracy for constant, accuracy, ident in shown
             if ident != family and abs(constant - chart.main_constant) <= CONSTANT_BAND])
        if ability is None:
            excluded[NO_COMPARABLE] += 1
            continue
        # Rating never falls as accuracy rises, so the goal is within ability
        # exactly when the best accuracy within ability already earns the gain.
        high = min(full, floor(ability * full + 1e-9))
        if high < low or gain(high) < GAIN:
            excluded[ACCURACY] += 1
            continue
        while low < high:
            middle = (low + high) // 2
            if gain(middle) >= GAIN:
                high = middle
            else:
                low = middle + 1
        required = low / full
        target = scenario(low)
        # Floored at -1: a demand twice the reach or more is equally far, and a
        # reach near zero must not turn the margin into an arbitrary number.
        margins = {name: max(-1., 1 - getattr(target, V2_COL_TO_ATTR[name]) / reach[name]) if reach[name] > 0 else -1.
                   for name in V2_DIM_COLUMNS}
        tightest = min(margins, key=margins.get)
        accuracy_ease = 1 - (1 - ability) / (1 - required) if required < 1 else 0.
        dimension_ease = fmean(margins.values())
        (rows if margins[tightest] >= 0 else beyond).append(dict(
            song_id=key[0], level=key[1], title=chart.title, is_unplayed=prior is None,
            accuracy=prior.accuracy if prior is not None else None,
            target_accuracy=required, ability_accuracy=ability,
            current_rating=baseline, rating_gain=gain(low),
            accuracy_ease=accuracy_ease, dimension_ease=dimension_ease,
            ease=(accuracy_ease + dimension_ease) / 2,
            tightest_dimension=tightest, tightest_margin=margins[tightest],
            within_reach=margins[tightest] >= 0))
    rows.sort(key=lambda r: (-r['ease'], r['song_id'], r['level']))
    # Too few within reach: add the charts whose worst dimension passes it by the least.
    beyond.sort(key=lambda r: (-r['tightest_margin'], -r['ease'], r['song_id'], r['level']))
    fill = beyond[:max(0, FILL_TO - len(rows))]
    excluded[DIMENSION] = len(beyond) - len(fill)
    rows += fill
    return EaseResult(rows[:limit], baseline, len(rows), excluded, len(fill))
