"""Monotone changes to an already admitted, family-distinct Bot sheet."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite

from .practice_preferences import CONFIG, stage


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
        return 'stable', (target - stable) / ceiling
    return 'gain', (target - current) / ceiling


def _distance(action, details):
    module = action['module']
    if module == 'pb':
        return _gap(action, details)
    if module == 'flag':
        fit = details.get('flagChallengeFit') or {}
        gap = fit.get('gapFractionOfCeiling')
        if _number(gap) and 0 < gap <= 1:
            return 'badge', gap
        current, target = action.get('currentScore'), action.get('target')
        if (_number(current) and _number(target) and 0 < current < target
                and details.get('scoreline') == target):
            return 'badge-line', (target - current) / target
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

    def harder_than(self, other):
        """Reject a tradeoff when different signals point in opposite directions."""
        if self.scale != other.scale or self == other:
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
    return Difficulty((kind, scale, grade is None), grade, distances)


def _variants(base, reserves, measures, occupied, admitted, intensity):
    """Each accepted exchange moves one slot in the requested direction."""
    hard = intensity == '挑战'
    weights = CONFIG['intensities'][intensity]
    group = base.copy()
    changes = []
    counts = Counter(stage(a) for a in group)
    # Allow two steps even in a two-seat group. Keep the original order on ties.
    budget = max(2, (len(base) + 1) // 2)
    positions = [i for i, a in enumerate(base) if a['actionId'] in measures]

    def priority(i):
        grade = stage(base[i])
        if grade is None:
            return (1, 0)
        return (0, grade if hard else -grade)

    positions.sort(key=priority)
    for i in positions:
        old = base[i]
        key, before = measures[old['actionId']]
        options = []
        for row in reserves[key]:
            if row['family'] in occupied:
                continue
            _, after = measures[row['actionId']]
            harder, easier = (after, before) if hard else (before, after)
            if not harder.harder_than(easier):
                continue
            grade = after.grade
            deficit = weights[grade] * len(base) - 100 * counts[grade] if grade is not None else 0
            options.append((deficit, row))
        for _, row in sorted(options, key=lambda pair: -pair[0]):
            trial = group.copy()
            trial[i] = row
            if not admitted(trial):
                continue
            group = trial
            occupied.add(row['family'])
            counts[stage(old)] -= 1
            counts[stage(row)] += 1
            changes.append(group)
            break
        if len(changes) >= budget:
            break
    return changes


def adjust(base, choices, intensity, last, previous, shared_scores, admitted):
    """Build both sides from the same slots, even when only one is requested.

    Replacements cannot displace another module or reintroduce a recent song.
    Save intermediate valid slates so a pool already ordered easiest-first
    can still give the middle setting a distinct selection.
    """
    occupied = {a['family'] for a in base}
    result = []
    for module, rows in choices.items():
        group = [a for a in base if a['module'] == module]
        if not group:
            continue
        measures, reserves = {}, defaultdict(list)
        for a in rows:
            measured = measure(a)
            if measured is None:
                continue
            family = a['family']
            key = (measured.scale, last.get(family, -1), family in previous)
            measures[a['actionId']] = key, measured
            if family not in occupied and a['actionId'] not in shared_scores:
                reserves[key].append(a)
        light = _variants(group, reserves, measures, occupied.copy(), admitted, '轻松')
        hard = _variants(group, reserves, measures, occupied.copy(), admitted, '挑战')
        lower = light[-1] if light else group
        upper = hard[-1] if hard else group
        occupied.update(a['family'] for a in lower + upper)
        middle = group
        if not light or not hard:
            steps = light or hard
            if len(steps) >= 2:
                # Coarse labels alone cannot justify moving the reference sheet.
                candidate = steps[len(steps) // 2 - 1]
                if all(measures[a['actionId']][1].distances
                       for a, b in zip(candidate, group) if a is not b):
                    middle = candidate
        result.extend({'轻松': lower, '均衡': middle, '挑战': upper}[intensity])
    return result
