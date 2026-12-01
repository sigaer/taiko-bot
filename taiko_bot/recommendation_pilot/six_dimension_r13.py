"""Profile-relative candidate matching on the existing Core achievement scale.

Target-axis load and off-axis capacity bottlenecks are independent signals. This
module does not identify hand technique, predict scores, infer training benefit,
change Rating, or grant Ready-Now. Thresholds are explicit pilot heuristics.
"""
from copy import deepcopy
from itertools import islice
from math import isfinite

from .six_dimension import ATTRIBUTES, DIMENSIONS, Reference, match


VERSION = 'bot-r1.3-six-dimension/1'
THRESHOLDS_VERSION = 'bot-r1.3-experimental-0.90-1.05-1.15'
_FEATURES = ('const', 'stamina', 'speed', 'rhythm', 'complex')
_BAND_ORDER = {'matched': 0, 'bounded-gap': 1, 'lighter': 2, 'over-demand': 3}
_OFF_AXIS_ORDER = {'within-capacity': 0, 'bounded-gap': 1, 'over-demand': 2}


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _target_band(ratio):
    if ratio > 1.15:
        return 'over-demand'
    if ratio > 1.05:
        return 'bounded-gap'
    return 'lighter' if ratio < .90 else 'matched'


def match_candidate(reference, feature, table, *, target_dimension):
    """Compare Core-derived demand with observed best20 reference capacities.

    Callers reuse six_dimension.build_reference with the intended best20 basis.
    Demand is evaluated at that same reference accuracy, in the exact same Core
    units as capacity. Unrelated feature fields (including BPM) are not inputs.
    """
    result = {'version': VERSION, 'status': 'unknown', 'band': 'unknown',
              'targetDimension': target_dimension if isinstance(target_dimension, str) else None,
              'source': 'core-v1:required_dims_for_target_accuracy',
              'thresholdsVersion': THRESHOLDS_VERSION,
              'provesTrainingValue': False, 'provesReadiness': False,
              'reasonCodes': [], 'limitations': [
                  'Observed-achievement capacities are not technical prerequisites.',
                  'Target-axis load does not prove a useful physical or technical stimulus.',
                  'Experimental ratio bands do not predict success or score targets.',
              ]}
    if target_dimension == 'daigouryoku':
        target_dimension = 'big_song'
        result['targetDimension'] = target_dimension
    if not isinstance(target_dimension, str) or target_dimension not in DIMENSIONS:
        result['reasonCodes'] = ['TARGET_DIMENSION_UNKNOWN']
        return result
    if (not isinstance(reference, Reference) or not isinstance(reference.capacity, (tuple, list))
            or len(reference.capacity) != len(DIMENSIONS)
            or any(not _positive(value) for value in reference.capacity)
            or not _positive(reference.accuracy) or reference.accuracy > 1
            or type(reference.chart_count) is not int or not 10 <= reference.chart_count <= 20
            or reference.basis not in ('rating', *ATTRIBUTES)):
        result['reasonCodes'] = ['OBSERVED_CAPACITY_UNKNOWN']
        return result
    if not isinstance(feature, dict) or any(not _positive(feature.get(key)) for key in _FEATURES):
        result['reasonCodes'] = ['CORE_CHART_FEATURE_UNKNOWN']
        return result
    if (not isinstance(table, (list, tuple)) or not table
            or any(not isinstance(point, (list, tuple)) or len(point) != 2
                   or not all(_positive(value) for value in point) for point in table)
            or any(table[index][0] >= table[index + 1][0] for index in range(len(table) - 1))):
        result['reasonCodes'] = ['CONST_TABLE_UNKNOWN']
        return result
    normalized = {key: feature[key] for key in _FEATURES}
    try:
        fit = match(reference, normalized, table)
    except (ArithmeticError, KeyError, TypeError, ValueError):
        fit = None
    if fit is None or any(not _positive(fit.get('ratios', {}).get(dim)) for dim in DIMENSIONS):
        result['reasonCodes'] = ['CORE_DEMAND_UNKNOWN']
        return result

    ratios = fit['ratios']
    target_ratio = ratios[target_dimension]
    target_band = _target_band(target_ratio)
    off_axis = {dim: ratios[dim] for dim in DIMENSIONS if dim != target_dimension}
    worst_off_axis = max(off_axis.values())
    off_band = ('over-demand' if worst_off_axis > 1.15 else
                'bounded-gap' if worst_off_axis > 1.05 else 'within-capacity')
    band = ('over-demand' if 'over-demand' in (target_band, off_band) else
            'bounded-gap' if 'bounded-gap' in (target_band, off_band) else target_band)
    result.update(status='available', band=band,
        ratios=deepcopy(ratios), capacity=deepcopy(fit['capacity']), demand=deepcopy(fit['demand']),
        referenceAccuracy=fit['referenceAccuracy'], referenceCharts=fit['referenceCharts'],
        referenceBasis=reference.basis,
        axes={dim: {'capacity': fit['capacity'][dim], 'demand': fit['demand'][dim],
                    'ratio': ratios[dim], 'direction': 'higher-demand-capacity-ratio-is-harder'}
              for dim in DIMENSIONS},
        targetAxis={'ratio': target_ratio, 'band': target_band,
                    'distanceFromReference': abs(1 - target_ratio)},
        offAxis={'worstRatio': worst_off_axis, 'band': off_band,
                 'bottleneckDimensions': [dim for dim, ratio in off_axis.items()
                                          if abs(ratio - worst_off_axis) <= 1e-12],
                 'exceededDimensions': [dim for dim, ratio in off_axis.items() if ratio > 1.05]},
        reasonCodes=['TARGET_AXIS_' + target_band.upper().replace('-', '_'),
                     'OFF_AXIS_' + off_band.upper().replace('-', '_')])
    return result


def _canonical(row):
    if not isinstance(row, dict):
        return None
    song_id, level = row.get('song_id'), row.get('level')
    explicit = row.get('canonicalChartId')
    numeric = (f'song:{song_id}:course:{level}'
               if type(song_id) is int and song_id > 0 and type(level) is int and 1 <= level <= 5
               else None)
    if explicit is not None:
        if not isinstance(explicit, str) or not explicit or numeric is not None and explicit != numeric:
            return None
        return explicit
    return numeric


def rank_pool(rows, matches_by_chart, *, limit=60):
    """Stably rank a bounded recall pool, preserving original rows and ties.

    Only the first 60 input rows are inspected. Unknown matches sort last and
    remain explicitly ineligible for any inference by this module. Priority is
    overall match band, off-axis burden band, target-axis distance, then off-axis
    worst ratio. This is an ordered policy, not an unvalidated weighted sum.
    It neither fills recommendations nor bypasses downstream evidence gates.
    """
    if type(limit) is not int or limit < 0:
        raise ValueError('limit must be a non-negative integer')
    if not isinstance(matches_by_chart, dict):
        matches_by_chart = {}
    try:
        bounded = list(islice(iter(rows), 60))
    except TypeError:
        return []
    def key(item):
        index, row = item
        chart = _canonical(row)
        fit = matches_by_chart.get(chart) if chart else None
        unknown = (4, 3, float('inf'), float('inf'), index)
        if not isinstance(fit, dict) or fit.get('status') != 'available' or fit.get('version') != VERSION:
            return unknown
        target, off = fit.get('targetAxis'), fit.get('offAxis')
        if not isinstance(target, dict) or not isinstance(off, dict):
            return unknown
        distance, worst = target.get('distanceFromReference'), off.get('worstRatio')
        if (not isinstance(fit.get('band'), str) or fit['band'] not in _BAND_ORDER
                or not isinstance(off.get('band'), str) or off['band'] not in _OFF_AXIS_ORDER
                or type(distance) not in (int, float) or not isfinite(distance) or distance < 0
                or not _positive(worst)):
            return unknown
        return (_BAND_ORDER[fit['band']], _OFF_AXIS_ORDER[off['band']], distance, worst, index)
    ordered = sorted(((index, row) for index, row in enumerate(bounded) if isinstance(row, dict)), key=key)
    return [deepcopy(row) for _, row in ordered[:min(limit, 60)]]
