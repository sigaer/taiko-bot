"""Monotone changes to an already admitted, family-distinct Bot sheet."""
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite

from .practice_preferences import stage
from . import pb_targets
from .intensity_plan import plan, preserves_mix


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _gap(action, details):
    """Distance beyond the player's stable estimate, or the observed PB for local goals."""
    target, current = action.get('target'), action.get('currentScore')
    ceiling = details.get('scoreCeiling')
    if not all(_number(n) for n in (current, target, ceiling)) or not 0 < current < target <= ceiling:
        return None
    stable = ((details.get('models') or {}).get('V1') or {}).get('stable')
    if _number(stable) and 0 < stable <= ceiling:
        return 'stable', ((target - stable) / ceiling, target - stable, target - current)
    return 'gain', ((target - current) / ceiling, target - current)


def _distance(action, details):
    module = action['module']
    if module == 'pb':
        return _gap(action, details)
    if module == 'flag':
        fit = details.get('flagChallengeFit') or {}
        gap = fit.get('gapFractionOfCeiling')
        current, target = action.get('currentScore'), action.get('target')
        if not (_number(current) and _number(target) and 0 < current < target):
            return None
        if _number(gap) and 0 < gap <= 1:
            peak, overall = fit.get('peakLoad'), fit.get('overallLoad')
            distances = (gap, target - current)
            if _number(peak):
                distances += (peak,)
                if _number(overall):
                    distances += (overall,)
            return 'badge', distances
        if details.get('scoreline') == target:
            return 'badge-line', ((target - current) / target, target - current)
    if module == 'specialist':
        fit = details.get('fit') or {}
        load = fit.get('load')
        if load is None:
            load = fit.get('referenceLoad')
        if _number(load) and load > 0:
            return 'load', load
    if module == 'crown':
        core = details.get('core') or {}
        primary, secondary = core.get('primary'), core.get('secondary')
        if action['kind'] == 'full_combo' and _number(primary) and _number(secondary):
            notes = action.get('totalNotes')
            if _number(notes) and notes > 0:
                return 'fc', (primary, secondary, primary / notes, secondary / notes)
            return 'fc', (primary, secondary)
        if action['kind'] == 'dondaful_combo':
            obs = details.get('dfAttempt') or {}
            ok, notes = obs.get('ok'), obs.get('notes')
            if _number(ok) and _number(notes) and 0 < ok <= notes:
                return 'df', (ok / notes, ok)
        if action['kind'] == 'clear' and _number(primary) and primary <= 1:
            return 'gauge', primary
    return None


@dataclass(frozen=True)
class Difficulty:
    scale: tuple
    grade: int | None
    distances: tuple
    stars: int
    constant: float | None

    def harder_than(self, other):
        """Reject a tradeoff when different signals point in opposite directions."""
        if self.scale != other.scale or self.stars < other.stars:
            return False
        if self.constant is not None and self.constant < other.constant:
            return False
        if self.grade == other.grade and self.distances == other.distances:
            return False
        if self.grade is not None and self.grade < other.grade:
            return False
        return all(a >= b for a, b in zip(self.distances, other.distances, strict=True))


def measure(action):
    """Only compare keys in the same group. No imputation across evidence types."""
    if action['kind'] == 'explore_chart':
        return None
    grade = stage(action)
    details = action['evidence'].get('details') or {}
    metric = _distance(action, details)
    if grade is None and metric is None:
        return None
    scale, distance = metric or ('stage', ())
    kind = action['kind'] if action['module'] == 'crown' else action['module']
    distances = distance if isinstance(distance, tuple) else (distance,)
    constant = action.get('mainConstant')
    if 'mainConstant' in action and (not _number(constant) or not constant):
        return None
    return Difficulty((kind, scale, grade is None, constant is None, len(distances)), grade, distances,
                      action['stars'], constant)


def adjust(base, choices, intensity, last, previous, shared_scores, admitted):
    """Reserve families across all variants so later modules never undo an earlier choice."""
    occupied = {a['family'] for a in base}
    result = []
    for module, rows in choices.items():
        group = [a for a in base if a['module'] == module]
        if not group:
            continue
        measures, keys, reserves = {}, {}, defaultdict(list)
        variants = {}
        for a in rows:
            if module == 'pb' and a.get('pbBaseId'):
                if a['actionId'] not in shared_scores:
                    variants[a['pbBaseId'], a['kind']] = a
                # Only independently supported stretch scores participate in
                # cross-chart search. The other tiers refine the chosen song.
                if a['kind'] != pb_targets.CHALLENGE or stage(a) != 2:
                    continue
            fit = measure(a)
            if fit is None:
                continue
            family, action_id = a['family'], a['actionId']
            key = (fit.scale, last.get(family, -1), family in previous)
            keys[action_id] = key
            measures[action_id] = fit
            if action_id not in shared_scores:
                reserves[key].append(a)
        groups = plan(group, reserves, keys, measures, occupied, admitted)
        if variants:
            _pb_scores(groups, variants, admitted)
        result.extend(groups[('轻松', '均衡', '挑战').index(intensity)])
    return result


def _pb_scores(groups, variants, admitted):
    """Refine every PB seat, even when no replacement song was available."""
    light, middle, hard = groups
    for i, (lo, mid, hi) in enumerate(zip(light, middle, hard, strict=True)):
        light[i] = variants.get((lo['actionId'], pb_targets.LIGHT), lo)
        higher = variants.get((hi['actionId'], pb_targets.CHALLENGE))
        if higher:
            trial = hard.copy()
            trial[i] = higher
            if preserves_mix(hard, trial) and admitted(trial):
                hard[i] = higher
        center = variants.get((mid['actionId'], pb_targets.BALANCED))
        if center is not None:
            # Lowering the middle target must not reverse a cross-chart gap.
            if light[i]['chart_id'] == mid['chart_id']:
                if light[i]['target'] <= center['target']:
                    middle[i] = center
            elif measure(center).harder_than(measure(light[i])):
                middle[i] = center
