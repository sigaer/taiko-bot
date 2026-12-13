"""Score scenarios and exact, request-local V2 Top20 counterfactuals."""

from bisect import bisect_left
from math import isfinite

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from sakura_taiko_core.rating.v2 import _calculate_v2_from_chart, aggregate_topN_value_v2
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records

from taiko_bot.recommendation_pilot.scoring_r18 import VERSION, score_ceiling


def _prior_counts(prior, notes):
    if not prior:
        return None
    try:
        counts = tuple(int(str(prior[k])) for k in ('good_cnt', 'ok_cnt', 'ng_cnt'))
    except (KeyError, TypeError, ValueError):
        return None
    return counts if min(counts) >= 0 and sum(counts) == notes else None


def _roll(line, prior, counts, points, half):
    """Only carry forward a PB's roll count if its complete score reconciles."""
    if counts:
        good, ok, _ = counts
        try:
            roll = int(str(prior['pound_cnt']))
            score = int(str(prior['high_score']))
            if roll >= 0 and good * points + ok * half + roll * 100 == score:
                return roll, 'personal-pb'
        except (KeyError, TypeError, ValueError):
            pass
    if line.get('roll_total_seconds') is None and line.get('balloon_hits') is None:
        return 0, 'no-roll-assumed'
    return (score_ceiling(line) - line['max_combo'] * points) // 100, VERSION


def scenario(chart, line, target_score, prior):
    """Round up to a feasible judgement lattice, conditional on the stated rolls.

    The same score can be earned at other accuracies. Keep as many previous
    misses as the target permits, then spend remaining loss on OKs. Without
    prior counts use the Core scoreline convention (all Good/OK).
    """
    notes = chart.total_notes
    if (not line or type(target_score) is not int or target_score <= 0
            or line.get('id', chart.song_id) != chart.song_id
            or line.get('level', chart.level) != chart.level
            or type(line.get('max_combo')) is not int or notes != line['max_combo'] or notes <= 0):
        return None
    points = line.get('initial_points')
    if type(points) is not int or points <= 0:
        return None
    half = points // 20 * 10
    if line.get('ok_points', half) != half:
        return None
    counts = _prior_counts(prior, notes)
    for field in ('roll_total_seconds', 'balloon_hits'):
        value = line.get(field)
        if value is not None and (type(value) not in (int, float) or not isfinite(value) or value < 0):
            return None
    roll, source = _roll(line, prior, counts, points, half)
    budget = notes * points + roll * 100 - target_score
    if budget < 0:
        return None
    miss = min(counts[2], budget // points) if counts else 0
    ok = min(notes - miss, (budget - miss * points) // (points - half))
    good = notes - ok - miss
    accuracy = (good + ok * .5) / notes
    if accuracy < .75:  # Center V2 rejects this performance.
        return None
    return dict(score=good * points + ok * half + roll * 100, threshold=target_score,
                accuracy=accuracy, badRate=miss / notes, good=good, ok=ok, miss=miss,
                roll=roll, rollSource=source, judgementSource='pb-misses' if counts else 'good-ok')


def _order(row):
    return -row.AI_rating, row.song_id, row.level


class Rating:
    """One immutable input snapshot. Selection caches live for this request only."""

    def __init__(self, records, songs, defaults, profile, refs):
        self.songs, self.defaults, self.profile, self.refs = songs, defaults, profile, refs
        self.results = compute_all_v2_from_userdata_records(
            records, song_map=songs, default_ids=defaults, profile=profile)
        self.baseline = self._aggregate(self.results)
        self._base = {self._identity((r.song_id, r.level)): r for r in self.results}
        self._targets = {}
        self._selection = None
        self._prepare(())
        self.top = {key[1:] for key in self._ranks}

    def _identity(self, key):
        return _get_recommend_identity_key(*key, self.defaults)

    def _aggregate(self, rows):
        return aggregate_topN_value_v2(rows, 'AI_rating', 20, full_score_refs=self.refs)

    def _target(self, key, accuracy, bad):
        spec = key, accuracy, bad
        if spec not in self._targets:
            if not (.75 <= accuracy <= 1 and 0 <= bad <= 1 - accuracy + 1e-12):
                raise ValueError('Invalid V2 target judgement rates')
            self._targets[spec] = _calculate_v2_from_chart(
                self.songs[key], accuracy_per=accuracy, bad_per=bad, profile=self.profile)
        return self._targets[spec]

    def _prepare(self, selected):
        if self._selection == selected:
            return
        previous = dict(self._base)
        seen = set()
        for key, accuracy, bad in selected:
            identity = self._identity(key)
            if identity in seen:
                raise ValueError('Duplicate family in joint simulation')
            seen.add(identity)
            previous[identity] = self._target(key, accuracy, bad)
        # Exactly one more substitution follows. Even if it removes a Top20
        # chart and demotes it, no chart below this Top21 can be promoted.
        head = sorted(previous.items(), key=lambda pair: _order(pair[1]))[:21]
        self._ranks = {identity: rank for rank, (identity, _) in enumerate(head[:20], 1)}
        self._previous = previous
        self._head = head
        self._orders = [_order(row) for _, row in head]
        self._current = self._aggregate(previous.values()) if selected else self.baseline
        self._selection = selected

    def simulate(self, key, scenario, selected=()):
        """Marginal gain after the selected scenarios. Ranks outside B20 are null."""
        self._prepare(tuple((k, s['accuracy'], s['badRate']) for k, s in selected))
        identity = self._identity(key)
        target = self._target(key, scenario['accuracy'], scenario['badRate'])
        before = self._ranks.get(identity)
        insertion = bisect_left(self._orders, _order(target))
        rank = insertion if before and before <= insertion else insertion + 1
        # If neither score belongs to B20, all twenty inputs are unchanged.
        after = self._current
        if before is not None or rank <= 20:
            remaining = [r for family, r in self._head if family != identity]
            after = self._aggregate([*remaining, target])
        if not isfinite(after):
            raise ValueError('Non-finite V2 result')
        displaced = None
        if before is None and rank <= 20 and len(self._ranks) == 20:
            displaced = self._head[19][0][1:]
        previous = self._previous.get(identity)
        return dict(currentRating=self._current, targetRating=after, gain=after - self._current,
                    currentSongRating=previous.AI_rating if previous else None,
                    targetSongRating=target.AI_rating, rankBefore=before,
                    rankAfter=rank if rank <= 20 else None, replaced=displaced)
