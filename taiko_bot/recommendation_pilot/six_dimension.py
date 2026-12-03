"""R1.1 observed-achievement matching, reusing Core's six-dimensional semantics.

This is a candidate suitability comparison, not a target reach predictor.
The original Core candidate generator and its raw strict interval remain M0.
"""
from dataclasses import dataclass
from math import isfinite
from statistics import median

DIMENSIONS = ('big_song', 'stamina', 'speed', 'accuracy_power', 'rhythm', 'complex')
ATTRIBUTES = ('daigouryoku', *DIMENSIONS[1:])


@dataclass(frozen=True)
class Reference:
    capacity: tuple[float, ...]
    accuracy: float
    chart_count: int
    basis: str


def build_reference(stats, *, basis='rating', default_ids=None):
    """Same selected best20 basis, unique chart families; never fill missing dimensions."""
    from sakura_taiko_core.recommendation.candidates import collapse_stats_for_recommendation
    if basis not in ('rating', *ATTRIBUTES):
        raise ValueError('Unknown six-dimensional basis')
    unique = collapse_stats_for_recommendation(stats, default_ids=default_ids or {})
    best = sorted(unique, key=lambda s: getattr(s, basis), reverse=True)[:20]
    valid = [s for s in best if 0 < s.accuracy <= 1 and all(
        isfinite(getattr(s, d)) and getattr(s, d) > 0 for d in ATTRIBUTES)]
    if len(valid) < 10:
        return None
    return Reference(tuple(median(getattr(s, d) for s in valid) for d in ATTRIBUTES),
                     median(s.accuracy for s in valid), len(valid), basis)


def chart_feature(song):
    from sakura_taiko_core.dimension.v1 import compute_AD_AE_AF_AG
    required = ('score', '复合处理', '平均密度', '瞬间密度', '叩き分け', 'BPM变化')
    if any(k not in song for k in required):
        return None
    metrics = compute_AD_AE_AF_AG(song)
    return dict(const=float(song['score']), stamina=metrics.stamina, speed=metrics.speed,
                rhythm=metrics.rhythm, complex=metrics.complex_proc)


def match(reference, feature, table):
    from sakura_taiko_core.recommendation.target_score import required_dims_for_target_accuracy
    if reference is None or feature is None:
        return None
    if any(not isfinite(v) or v <= 0 for v in feature.values()):
        return None
    demand = required_dims_for_target_accuracy(feature=feature,
        target_accuracy=reference.accuracy, const_table=table)
    if demand is None or any(not isfinite(demand[d]) or demand[d] <= 0 for d in DIMENSIONS):
        return None
    ratios = {d: demand[d] / capacity for d, capacity in zip(DIMENSIONS, reference.capacity)}
    # Every dimension points the same way: greater demand/capacity is more demanding.
    # No reward for an absolute deviation, and no raw-metric/player-score subtraction.
    worst = max(ratios.values())
    focus = 'big_song' if reference.basis == 'daigouryoku' else reference.basis
    focus_ratio = ratios.get(focus, worst)
    band = ('over-demand' if worst > 1.15 else 'bounded-gap' if worst > 1.05
            else 'lighter' if focus_ratio < .9 else 'matched')
    return dict(ratios=ratios, worstRatio=worst, focusDistance=abs(1 - focus_ratio),
                band=band, referenceAccuracy=reference.accuracy,
                referenceCharts=reference.chart_count, capacity=dict(zip(DIMENSIONS, reference.capacity)),
                demand=demand, source='core-v1:required_dims_for_target_accuracy',
                thresholdsVersion='bot-r1.1-experimental-0.90-1.05-1.15')
