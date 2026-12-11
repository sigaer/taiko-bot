"""Resolve each chart's training intent before source/axis quotas can consume it.

Support margins describe headroom above existing structural admission gates,
not a player's success probability. Personal load gates remain with generators.
"""
from collections import defaultdict
from math import isfinite
from .practice_structure_limits import SPEED_TRAINING, STAMINA, COMPLEX, RHYTHM, BURST, PRECISION

VERSION = 'specialist-direction/1'
STRONG_MARGIN = 1.25
SOURCES = {'deep': 0, 'v2': 1, 'v1': 2}


def _number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _margin(values):
    if any(_number(value) is None for value, _ in values):
        return None
    return max(0., min(value / floor for value, floor in values))


def support(axis, entry):
    """Compare demonstrated stimulus against that axis's own structural floors."""
    stimulus = entry.get('stimulus') or {}
    timing = entry.get('timing') or {}
    if (not entry.get('sourceHash') or stimulus.get('source_hash') != entry['sourceHash']
            or stimulus.get('chart_id') != entry.get('id') or stimulus.get('status') != 'available'):
        return None
    if axis == 'accuracy_power':
        if timing.get('sourceHash') != entry['sourceHash']:
            return None
        whole = timing.get('whole') or {}
        quarters = timing.get('quarters') or []
        if len(quarters) != 4:
            return None
        stable, seconds = _number(whole.get('stable')), _number(whole.get('seconds'))
        stable_seconds = stable * seconds if stable is not None and seconds is not None else None
        return _margin([(whole.get('stable'), PRECISION['stable']), (whole.get('repeat'), PRECISION['repeat']),
                        (stable_seconds, PRECISION['seconds']),
                        (timing.get('patternStability'), PRECISION['pattern']), (timing.get('practiceBars'), PRECISION['bars']),
                        *((q.get('stable'), PRECISION['quarter']) for q in quarters),
                        ((timing.get('lastQuarter') or {}).get('stable'), PRECISION['tail']),
                        ((timing.get('lastFourBars') or {}).get('stable'), PRECISION['tail'])])
    if axis == 'burst':
        burst = entry.get('burst') or {}
        if not burst.get('supported') or burst.get('sourceHash') != entry['sourceHash']:
            return None
        return _margin([(burst.get('count'), BURST['groups']), (burst.get('bars'), BURST['bars'])])
    # V1's high-speed-processing intent is deliberately distinct from V2
    # handspeed for weakness diagnosis, but both require sustained speed proof.
    structural_axis = 'speed' if axis == 'high_speed_processing' else axis
    if structural_axis not in ('speed', 'stamina', 'complex', 'rhythm'):
        return None
    dimension = (stimulus.get('dimensions') or {}).get(structural_axis) or {}
    if not dimension.get('supported'):
        return None
    metrics = dimension.get('metrics') or {}
    floors = {'speed': SPEED_TRAINING, 'stamina': STAMINA, 'complex': COMPLEX, 'rhythm': RHYTHM}[structural_axis]
    values = [(dimension.get('duration'), floors['seconds']), (dimension.get('coverage'), floors['coverage'])]
    if structural_axis == 'speed':
        values += [(metrics.get('longestSectionSeconds'), floors['longest']), (metrics.get('longestFastMeasures'), floors['bars'])]
    elif structural_axis == 'stamina':
        values.append((metrics.get('longestSectionSeconds'), floors['longest']))
    elif structural_axis == 'complex':
        values.append((metrics.get('longestMixedNotes'), floors['notes']))
    elif structural_axis == 'rhythm':
        transitions = (metrics.get('transitions') or {}).values()
        runs = metrics.get('longestRunNotes') or {}
        counts = [*transitions, runs.get('12', 0), runs.get('24', 0)]
        if any(_number(v) is None for v in counts):
            return None
        values.append((max(sum(transitions) / floors['transitions'],
                           max(runs.get('12', 0), runs.get('24', 0)) / floors['run']), 1))
    return _margin(values)


def dimension(action, fallback):
    kind = action.get('kind', '')
    return kind.removeprefix('train_') if kind.startswith('train_') else fallback


def assessment(source, axis, rank, action, entry, profile):
    pool_axis = axis
    axis = dimension(action, axis)
    details = action['evidence'].get('details') or {}
    fit = details.get('fit') or {}
    # Do not attach new/unbound structure to a historical candidate.
    margin = (support(axis, entry) if entry.get('id') == action['chart_id']
              and details.get('sourceHash') == entry.get('sourceHash') else None)
    margin = round(margin, 6) if margin is not None else None
    band = (0 if margin is None or margin < 1 else
            3 if margin >= 2 else 2 if margin >= STRONG_MARGIN else 1)
    personal = profile.get(axis) or {}
    deficit = _number(personal.get('relativeDeficit')) or 0.
    weak = (axis in action.get('weak_dimensions', ()) or
            ((_number(personal.get('coverage')) or 0) >= 20 and deficit >= .01))
    direct = fit.get('source') == 'direct' or details.get('evidenceType') == 'same-chart'
    load = _number(fit.get('load'))
    if load is None:
        load = _number(fit.get('referenceLoad'))
    return dict(source=source, dimension=axis, poolDimension=pool_axis, supportBand=band,
                supportMargin=margin,
                weak=weak, relativeDeficit=round(deficit, 6) if weak else 0., direct=direct,
                confidence=action['evidence'].get('confidence'), load=load,
                stage=fit.get('stage'), rank=rank)


def _key(score, action):
    return (-score['supportBand'], -score['weak'], -score['relativeDeficit'],
            -score['direct'], {'高': 0, '中': 1, '有限': 2}.get(score['confidence'], 3),
            -(min(score['supportMargin'], 2) if score['supportMargin'] is not None else 0),
            SOURCES.get(score['source'], 3),
            abs(score['load'] - .96) if score['load'] is not None else float('inf'),
            score['dimension'], action.get('kind', ''), action['goal'], action.get('actionId', ''))


def resolve(groups, index, profile):
    """Return one immutable original goal per chart, with auditable alternatives."""
    charts = defaultdict(list)
    for (source, axis), actions in groups.items():
        for rank, action in enumerate(actions):
            details = action['evidence'].get('details') or {}
            if (details.get('fit') or {}).get('reasons'):
                continue
            score = assessment(source, axis, rank, action, index.get(action['chart_id'], {}), profile)
            charts[action['chart_id']].append((score, action))
    winners = []
    for cid in sorted(charts):
        options = sorted(charts[cid], key=lambda item: _key(*item))
        chosen, action = options[0]
        evidence = action['evidence']
        details = dict(evidence.get('details') or {})
        details.update(algorithm=chosen['source'], directionChoice=dict(
            version=VERSION, dimension=chosen['dimension'],
            criteria='structural-support-then-personal-weakness',
            candidates=[dict(score) for score, _ in options]),
            alternativeGoals=[dict(source=score['source'], dimension=score['dimension'],
                                   goal=other['goal'], reason=other['reason'],
                                   evidence=other['evidence'].get('details') or {})
                              for score, other in options[1:]])
        # Expiry belongs to the selected original goal. Alternatives do not
        # grant its evidence or shorten its independently valid lifetime.
        result = dict(action, evidence=dict(evidence, details=details),
                      weak_dimensions=[chosen['dimension']] if chosen['weak'] else [])
        winners.append((chosen['source'], chosen['poolDimension'], chosen['rank'], result))
    return winners
