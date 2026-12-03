"""Difficulty fit for *eligible* Stable FLAG actions, with no change to the goal.

prepare binds the existing native V2 profile and same-revision structure index to
a PlayerSnapshot. calibrate ranks Core/B4-admitted actions, preserving their
individual goal, scoreline and readiness evidence.
"""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import replace
from math import isfinite

from .contracts import ModuleResult

VERSION = 'flag-fit/1'
AXES = ('stamina', 'speed', 'burst', 'accuracy_power', 'rhythm', 'complex')
LOCAL_AXES = ('stamina', 'speed', 'rhythm', 'complex')


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _rank(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and 2 <= value <= 8 else 0


def _local(row, cid, notes):
    section = row.get('stimulus', {})
    if (row.get('id') != cid or row.get('error') or not row.get('sourceHash')
            or section.get('chart_id') != cid or section.get('status') != 'available'
            or section.get('source_hash') != row['sourceHash'] or row.get('notes') != notes
            or section.get('metrics', {}).get('noteCount') != notes):
        return None
    local = {}
    for axis in LOCAL_AXES:
        value = section.get('dimensions', {}).get(axis, {}).get('coverage')
        if type(value) not in (int, float) or not 0 <= value <= 1:
            return None
        local[axis] = value
    return dict(coverage=local, sourceHash=row['sourceHash'])


def prepare(snapshot, *, axes, ratings, rating_v2, structures):
    """Use _v2_profile outputs and index rows verified against catalog_revision."""
    rows = {}
    completed = defaultdict(dict)
    capacities = {k: axes[k]['capacity'] for k in AXES if k in axes and
                  axes[k].get('coverage', 0) >= 20 and _number(axes[k].get('capacity'))}
    for chart in snapshot.charts:
        model = ratings.get(chart.chart_id, {})
        demand = model.get('demand', {})
        overall = model.get('overallDemand')
        if not (_number(overall) and _number(rating_v2) and len(capacities) == len(AXES)
                and all(_number(demand.get(k)) for k in AXES) and model.get('actual')):
            continue
        rows[chart.chart_id] = dict(overall=overall, axes={k:demand[k]/capacities[k] for k in AXES},
            local=_local(structures.get(chart.chart_id, {}), chart.chart_id, model['totalNotes']))
        # Compare completed flags at least as demanding in rank on the same
        # difficulty family (Oni and Ura share the same scale).
        difficulty = min(chart.course, 4)
        for rank in range(5, _rank(chart.record.get('best_score_rank')) + 1):
            peers = completed[difficulty, rank]
            peers[chart.family] = max(overall, peers.get(chart.family, 0))
    return dict(publication=snapshot.publication, fingerprint=snapshot.fingerprint,
                catalog=snapshot.catalog_revision, ratingV2=rating_v2, capacities=capacities,
                completed={f'{c}:{r}':sorted(peers.values()) for (c,r),peers in completed.items()}, rows=rows)


def _classify(action, chart, context):
    row = context['rows'].get(chart.chart_id)
    if not row:
        return dict(band=None, missing='native_profile_or_chart')
    overall = row['overall'] / context['ratingV2']
    peak = max(row['axes'].values())
    result = dict(ratingV2=context['ratingV2'], overallDemand=row['overall'], overallLoad=overall,
                  dimensionLoads=row['axes'], peakLoad=peak)
    # A supported unusually hard axis can veto a candidate even without a
    # usable local structure or a broad distribution of completed badges.
    if peak > 1.12 or overall > 1.12:
        return dict(result, band='Overreach')
    ceiling = chart.evidence.get('row', {}).get('scoreCeiling')
    rank = action.lifecycle.threshold
    history = context['completed'].get(f'{min(chart.course,4)}:{rank}', ())
    if (not row['local'] or len(history) < 5 or not _number(ceiling)
            or not _number(chart.current_pb) or not _number(action.target)
            or not chart.current_pb < action.target <= ceiling
            or action.evidence.details.get('rollSpeedIPS') != 20):
        return dict(result, band=None, missing='structure_scoring_or_completed_flags')
    middle = (bisect_left(history, row['overall']) + bisect_right(history, row['overall'])) / (2 * len(history))
    gap = (action.target - chart.current_pb) / ceiling
    coverage = row['local']['coverage']
    local_load = max((row['axes'][k] for k in LOCAL_AXES if coverage[k] >= .15), default=0.)
    # Thresholds are ratios of individual observed capacity. Neither stars nor
    # population percentiles admit a chart that the original model excluded.
    high_load = max(peak, overall)
    if gap > .12 or (local_load > 1.06 and gap > .06):
        band = 'Overreach'
    elif high_load > 1.025 or (high_load >= .94 and (gap > .065 or local_load > 1.015)):
        band = 'Stretch'
    elif high_load >= .84 and (middle >= .55 or gap >= .025 or local_load >= .86):
        band = 'Growth'
    else:
        band = 'Comfort'
    return dict(result, band=band, completedCount=len(history), completedDifficultyPercentile=middle,
                scoreGap=action.target-chart.current_pb, gapFractionOfCeiling=gap,
                scoreCeiling=ceiling, localLoad=local_load, localStructure=row['local'], rollSpeedIPS=20)


def _slates(buckets):
    # Preserve original stability ordering within each difficulty band. When a
    # complete slate exists, reserve room for two stretch and one comfort goal.
    ordered = []
    while any(buckets.values()):
        slate = []
        for band, limit in (('Growth', 7), ('Stretch', 2), ('Comfort', 1),
                            ('Growth', 10), ('Comfort', 10), (None, 10)):
            take = min(limit, 10-len(slate), len(buckets[band]))
            slate.extend(buckets[band].popleft() for _ in range(take))
        ordered.extend(slate)
    return ordered


def calibrate(snapshot, result):
    if result.module != 'flag':
        raise ValueError('FLAG fit requires a Stable FLAG module result')
    ctx = snapshot.context.get('flag_fit', {})
    if not ctx:
        return result
    if (ctx['publication'], ctx['fingerprint'], ctx['catalog']) != (
            snapshot.publication, snapshot.fingerprint, snapshot.catalog_revision):
        raise ValueError('FLAG fit scope differs from the original action scope')
    charts = {chart.chart_id: chart for chart in snapshot.charts}
    counts = Counter()
    buckets = defaultdict(deque)
    for action in result.candidates:
        fit = _classify(action, charts[action.chart_id], ctx)
        band = fit['band']
        counts[band or 'ungraded'] += 1
        if band != 'Overreach':
            details = dict(action.evidence.details, flagChallengeFit=dict(fit, version=VERSION))
            buckets[band].append(replace(action, evidence=replace(action.evidence, details=details)))
    return ModuleResult('flag', tuple(_slates(buckets)), dict(result.diagnostics, challengeFit=dict(counts)))
