"""Private, point-in-time inputs for V3. No attempt probabilities are inferred here."""
from collections import defaultdict
from statistics import fmean, median

from sakura_taiko_core.rating import v2
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records

from taiko_bot.portfolio.crown import _count
from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
from taiko_bot.recommendation_pilot.v2_neighbors import V2Neighbors
from taiko_bot.recommendation_pilot.v2_prediction_r18 import FEATURES, features, quantile

VERSION = 'personal-v3/1'


def style_for(axes, refs, count):
    """Group by relative strength. Sparse profiles must not contribute to cohorts."""
    normalized = {d: axes[d] / refs[d].fullA for d in v2.V2_DIM_COLUMNS}
    best = max(normalized, key=normalized.get)
    if count < 20 or normalized[best] - median(normalized.values()) < .03:
        return '均衡'
    return best


def _vector(chart, line):
    if (not chart or not line or line.get('id', chart.song_id) != chart.song_id
            or line.get('level', chart.level) != chart.level):
        return None, None
    ceiling = score_ceiling(line)
    # A raw score table lacks roll duration. Retain its chart-specific Goku
    # reference for normalization only, never as a physical limit on rolls.
    if ceiling and 'roll_total_seconds' not in line and 'balloon_hits' not in line:
        ceiling = max(ceiling, _count(line, 'goku_score') or 0)
    return features(chart, line, ceiling), ceiling


def _index(rows):
    # Same-course R1.8 geometry. Only the features determine the IQR.
    # No future observations or candidate PB labels enter distance estimates.
    widths = [quantile(col, .75) - quantile(col, .25)
              for col in zip(*(r['vector'] for r in rows.values()))]
    return V2Neighbors(rows, widths)


def _timeline(history, defaults):
    series = defaultdict(list)
    for snapshot in history:
        observed = {}
        for row in snapshot:
            sid, level = _count(row, 'song_no'), _count(row, 'level')
            pb = _count(row, 'high_score')
            if sid and level in (4, 5) and pb:
                key = defaults.get(sid, sid), level
                observed[key] = None if key in observed else (pb, _count(row, 'stage_cnt'))
        for key, item in observed.items():
            if item and (not series[key] or item != series[key][-1]):
                series[key].append(item)
    return series


def _changes(series, current):
    """Only count observable replay intervals, not duplicate publication snapshots."""
    pb = _count(current, 'high_score')
    stages = _count(current, 'stage_cnt')
    previous = [*series, (pb, stages)]
    deltas = []
    for (before, a), (after, b) in zip(previous, previous[1:]):
        if after < before or (a is not None and b is not None and b < a):
            return None  # Different or reset history.
        if after > before or (a is not None and b is not None and b > a):
            deltas.append(after - before)
    return deltas


def _estimate(pb, changes, ratios, ceiling, adjustment):
    """Conditional PB at the next observed play interval, in score units."""
    center = quantile(ratios, .50) * ceiling if ratios else None
    low = quantile(ratios, .25) * ceiling if ratios else None
    spread = round(quantile(ratios, .75) * ceiling - low) if ratios else None
    if pb is None:
        # Other charts contain accumulated PBs. A first challenge discounts
        # their median, especially if the player's comparable PBs vary widely.
        prediction = (low + center) / 2 + adjustment
        uncertainty = max(25000, spread)
    else:
        # As the observed replay history grows it dominates any transfer.
        # Cap neighbor transfer at two percentage points (R3 local support).
        transfer = min(.02 * ceiling, max(0, ((center or pb) - pb) / 3))
        recent = changes[-4:]
        trend = min(.02 * ceiling, median(recent)) if recent else 0
        headroom = max(0, ceiling - pb)
        step = (min(.005 * ceiling, .1 * headroom) + transfer + len(recent) * trend)
        gain = max(0, (step + adjustment / 3) / (1 + len(recent)))
        prediction = pb + min(headroom, gain)
        uncertainty = max(5000, (spread if spread is not None else 80000) / 2,
                          max(recent) - min(recent) if recent else 0)
    return prediction, round(uncertainty), spread


class Personal:
    """The caller supplies a frozen snapshot and earlier snapshots in time order."""

    def __init__(self, results, songs, defaults, profile, refs, history=(), *, lines=None):
        self.songs, self.defaults, self.profile, self.refs = songs, defaults, profile, refs
        self.axes = v2.compute_dim_topN_means_v2(results, full_score_refs=refs)
        self.count = len(results)
        self.style = style_for(self.axes, refs, self.count)
        top = sorted(results, key=lambda r: -r.AI_rating)[:20]
        self.accuracy = median(r.accuracy for r in top) if top else None
        self.bad = median(r.bad_rate for r in top) if top else None
        self.history = _timeline(history, defaults)
        self.trend = None
        if history:
            last = compute_all_v2_from_userdata_records(
                history[-1], song_map=songs, default_ids=defaults, profile=profile)
            if len(last) >= 20 and self.count >= 20:
                previous = v2.compute_dim_topN_means_v2(last, full_score_refs=refs)
                self.trend = {d: value - previous[d] for d, value in self.axes.items()}

        self.played = {(defaults.get(r.song_id, r.song_id), r.level) for r in results}
        self.with_lines = lines is not None
        pools = defaultdict(dict)
        for row in results:
            if row.level not in (4, 5) or row.high_score <= 0:
                continue
            key = row.song_id, row.level
            chart = songs[key]
            if self.with_lines:
                vector, ceiling = _vector(chart, lines.get(key))
                if not vector or row.high_score > 1.1 * ceiling:
                    continue
                ratio = min(row.high_score / ceiling, 1.)
            else:
                vector = tuple(getattr(chart, name) for name in FEATURES[:-1])
                ratio = row.accuracy
            family = defaults.get(row.song_id, row.song_id)
            pools[row.level][family] = dict(chart=key, family=family, ratio=ratio, vector=vector)
        self.index = {level: _index(rows) for level, rows in pools.items() if len(rows) >= 3}

    def _demand(self, chart):
        # Same native reference performance as specialist_p2_profile._v2_profile.
        result = v2._calculate_v2_from_chart(chart, accuracy_per=self.accuracy,
                                             bad_per=self.bad, profile=self.profile)
        demand = {d: getattr(result, v2.V2_COL_TO_ATTR[d]) for d in self.axes}
        gaps = {d: value - demand[d] for d, value in self.axes.items()}
        margins = [gap / self.refs[d].fullA for d, gap in gaps.items()]
        # The largest shortfall cannot be fully cancelled by the other axes.
        adjustment = round(max(-20000, min(10000, 80000 * (.7 * min(margins) + .3 * fmean(margins)))))
        axis = max(demand, key=lambda d: demand[d] / self.refs[d].fullA)
        return demand, gaps, adjustment, axis

    def predict(self, key, line, prior, cohort=None):
        chart = self.songs.get(key)
        vector, ceiling = _vector(chart, line)
        if not vector or self.count < 3 or key[1] not in (4, 5):
            return None
        family = self.defaults.get(key[0], key[0])
        series = self.history.get((family, key[1]), [])
        index = self.index.get(key[1])
        if not self.with_lines:
            vector = tuple(getattr(chart, name) for name in FEATURES[:-1])
        nearby = index.nearest(vector) if index else []
        neighbors = [r for _, r in nearby or [] if r['family'] != family]
        n = len(neighbors)
        pb = _count(prior, 'high_score') if prior is not None else None
        if prior is None:
            if series or (family, key[1]) in self.played or n < 6 or len(index.pool) < 20:
                return None
            changes = []
        else:
            sid = _count(prior, 'song_no')
            if (not pb or (sid is not None and self.defaults.get(sid, sid) != family)
                    or ('level' in prior and _count(prior, 'level') != key[1])):
                return None
            changes = _changes(series, prior)
            if changes is None or (n < 3 and not changes and self.count < 20):
                return None

        demand, gaps, adjustment, axis = self._demand(chart)
        ratios = [r['ratio'] for r in neighbors] if n >= 3 else []
        estimate, error, iqr = _estimate(pb, changes, ratios, ceiling, adjustment)
        correction = 0
        if cohort and self.count >= 20 and len(changes) < 2:
            # An admitted peer PB distribution can nudge a weak estimate.
            # It is never a forecast or a success rate on its own.
            strength = .1 if pb is None else .04
            correction = round(strength * max(-50000, min(50000, cohort['p50'] - estimate)))
        predicted = max(pb or 0, min(ceiling, round(estimate + correction)))
        confidence = 'low'
        if self.count >= 20 and n >= 6 and iqr <= 80000:
            if min(chart.complex, chart.rhythm, chart.stamina, chart.burst, chart.handspeed) > 0:
                if pb and len(changes) >= 3 and n >= 12 and error <= 15000:
                    confidence = 'high'
                elif pb or (n >= 12 and cohort):
                    confidence = 'medium'
        reason = f'参考你在 {n} 张相似谱面的表现' if ratios else '参考你的本谱成绩'
        recent = changes[-4:]
        return dict(version=VERSION, predictedScore=predicted, uncertainty=error,
                    confidence=confidence, axis=axis, demand=demand, gaps=gaps,
                    reason=reason + f'，重点留意{axis}。', axes=self.axes, style=self.style,
                    axisTrend=self.trend, axisAdjustment=adjustment, sampleCount=self.count,
                    referenceAccuracy=self.accuracy, referenceBadRate=self.bad,
                    currentScore=pb, bestScore=pb, recentChanges=recent,
                    recentChangeRange=max(recent) - min(recent) if len(recent) >= 2 else None,
                    observedIntervals=len(changes), similarCount=n, similarIQR=iqr,
                    similarMedian=round(quantile(ratios, .5) * ceiling) if ratios else None,
                    cohortAdjustment=correction, firstChallenge=pb is None)
