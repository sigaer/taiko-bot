"""Choose comparable light / balanced / challenging targets for one allocation."""
from collections import Counter

from .intensity_material import PB_CHALLENGE
from .practice_preferences import CONFIG, stage


def _step(easier, harder):
    """Saturating rewards for useful spacing. Never promote an extreme outlier for its size."""
    if not harder.harder_than(easier):
        return 0
    if harder.constant is None:
        return 1
    # Saturate the fit gain at one grade, or at an actionable goal difference.
    gain = 1 if harder.grade != easier.grade else 0
    if harder.distances:
        scale = harder.scale[1]
        unit = {'load': .035, 'fc': 1, 'df': .001, 'gauge': .01,
                'gain': .01, 'stable': .01, 'badge': .015, 'badge-line': .015}[scale]
        gain = max(gain, min(1, (harder.distances[0] - easier.distances[0]) / unit))
        if scale == 'fc':
            gain = max(gain, min(1, (harder.distances[1] - easier.distances[1]) / 25))
    return (1 + gain + min(1, harder.constant - easier.constant)
            + .6 * (harder.stars > easier.stars))


def _preserves_mix(before, after):
    module = before[0]['module']
    if module in ('pb', 'specialist'):
        limit = max((len(after) + 1) // 2, sum(stage(a) == 2 for a in before))
        if sum(stage(a) == 2 for a in after) > limit:
            return False
    return module != 'specialist' or len({a['kind'] for a in after}) >= len({a['kind'] for a in before})


def _slot(options, original, measures, groups, i, admitted):
    """Search a bounded shortlist in native rank order, retaining the original as fallback."""
    light, middle, hard = groups
    current = measures[original['actionId']]
    # Retain the native reference for sparse materials without a bound V2 chart.
    rich = current.constant is not None and bool(current.distances)
    choices = []
    challenges = []
    for row in [original, *options]:
        if rich and row['module'] == 'pb':
            # Avoid promoting a very low historical score as a stretch opportunity.
            if row['target'] - row['currentScore'] > .12 * row['evidence']['details']['scoreCeiling']:
                continue
        if row['kind'] == PB_CHALLENGE:
            if len(challenges) < 20:
                challenges.append(row)
        elif len(choices) < 65:
            choices.append(row)

    def valid(group, row):
        if row is original:
            return True
        trial = group.copy()
        trial[i] = row
        return (not rich or _preserves_mix(group, trial)) and admitted(trial)

    def side(group, label, candidates):
        weights = CONFIG['intensities'][label]
        counts = Counter(stage(a) for a in group)
        hard_side = label == '挑战'
        result = []
        for rank, row in enumerate(candidates):
            fit = measures[row['actionId']]
            if fit.grade is None:
                bias = 0
            else:
                bias = weights[fit.grade] / 100 - counts[fit.grade] / len(group)
            if rich:
                # Preserve native relevance within a band and prefer supported breakthroughs.
                bias = .4 * bias - rank / 80
                if hard_side and fit.grade == 2:
                    bias += .65
                if row['kind'] == PB_CHALLENGE:
                    bias += 1
            result.append((row, fit, bias))
        return result

    lower = side(light, '轻松', choices)
    upper = side(hard, '挑战', choices[:32] + challenges + choices[32:])

    def best_edge(anchor, candidates, group, harder):
        best, score = anchor, 0
        center = measures[anchor['actionId']]
        for row, fit, bias in candidates:
            step = _step(center, fit) if harder else _step(fit, center)
            if not step:
                continue
            value = step + bias
            if value > score and valid(group, row):
                best, score = row, value
        return best, score

    result, best = (original, original, original), (0, 0)
    for rank, anchor in enumerate(choices[:20] if rich else [original]):
        if not valid(middle, anchor):
            continue
        lo, left = best_edge(anchor, lower, light, False)
        hi, right = best_edge(anchor, upper, hard, True)
        if not left and not right:
            continue
        if (not left and not valid(light, anchor)) or (not right and not valid(hard, anchor)):
            continue
        # Prefer a genuine three-way progression to a large one-sided change.
        score = (bool(left) + bool(right), left + right + min(left, right)
                 - .06 * rank - .6 * (anchor is not original))
        if score > best:
            result, best = (lo, anchor, hi), score
    return result


def plan(base, reserves, keys, measures, occupied, admitted):
    groups = [base.copy() for _ in range(3)]
    budget = max(2, (len(base) + 1) // 2)
    if any(measures[a['actionId']].constant is not None for a in base if a['actionId'] in measures):
        budget = max(2, len(base) - 1)
    changes = [[], []]
    for i, original in enumerate(base):
        key = keys.get(original['actionId'])
        if key is None:
            continue
        options = [a for a in reserves[key] if a['family'] not in occupied
                   or a['kind'] == PB_CHALLENGE and a['chart_id'] == original['chart_id']]
        if not options:
            continue
        variants = _slot(options, original, measures, groups, i, admitted)
        if all(a is original for a in variants):
            continue
        for group, a in zip(groups, variants, strict=True):
            group[i] = a
            occupied.add(a['family'])
        for side, index in enumerate((0, 2)):
            if variants[index] is not variants[1]:
                changes[side].append(i)
        budget -= 1
        if not budget:
            break
    # A one-sided supply can still yield a distinct intermediate sheet.
    if not all(changes):
        steps = changes[0] or changes[1]
        if len(steps) >= 2:
            middle = groups[1].copy()
            for i in steps[:len(steps)//2]:
                middle[i] = groups[0 if changes[0] else 2][i]
            if (all(measures[middle[i]['actionId']].distances for i in steps)
                    and not any(a['kind'] == PB_CHALLENGE for a in middle)
                    and _preserves_mix(groups[1], middle) and admitted(middle)):
                groups[1] = middle
    return groups
