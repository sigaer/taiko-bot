"""Choose weekly exercises within the owner's display and the frozen R0 reward limits."""
from collections import Counter
from importlib.resources import files
import json

from .planning import available, nominal

CONFIG = json.loads(files(__package__).joinpath('plan.v1.json').read_text(encoding='utf-8'))
LEVELS = ('daily', 'growth', 'stretch')


def level(spec):
    action = spec.get('action') or {}
    if spec['category'] in ('discovery', 'replay'):
        return 'daily'
    if (action.get('trainingStage') == '挑战' or action.get('readiness') == 'reasonable_stretch'
            or (action.get('module') == 'crown' and spec.get('after') == 3)):
        return 'stretch'
    if action.get('trainingStage') == '进阶':
        return 'growth'
    if action.get('trainingStage') == '巩固' or action.get('readiness') == 'ready_now':
        return 'daily'
    return 'growth'


def quotas(count, intensity):
    weights = CONFIG['intensities'][intensity]
    slots = [count * weight // 100 for weight in weights]
    order = sorted(range(3), key=lambda i: -(count * weights[i] % 100))
    for i in order[:count - sum(slots)]:
        slots[i] += 1
    excess = max(0, slots[2] - CONFIG['challenge_limit'])
    slots[1] += excess
    slots[2] -= excess
    if count and not slots[0]:
        donor = 1 if slots[1] else 2
        slots[donor] -= 1
        slots[0] += 1
    return dict(zip(LEVELS, slots))


def behavior(spec):
    return spec.get('behavior_category') or spec['category']


def goal_key(spec):
    # A new batch can carry the same goal. Compare its predicate independently
    # of the receipt so a player cannot cycle a discarded goal back in.
    return (spec['chart'], spec['category'], spec['kind'], spec.get('after'),
            (spec.get('predicate') or {}).get('kind'),
            json.dumps((spec.get('predicate') or {}).get('lifecycle'), sort_keys=True))


def fits(rules, candidate, selected, crowns):
    if not available(candidate, crowns):
        return False
    if any(s['chart'] == candidate['chart'] for s in selected):
        return False
    category, kind = candidate['category'], candidate['kind']
    group = [s for s in selected if s['category'] == category]
    config = rules['categories'][category]
    if len(group) >= config.get('limit', config['cap']):
        return False
    if sum(s['kind'] == kind for s in group) >= config.get('limits', {}).get(kind, config['cap']):
        return False
    return sum(nominal(rules, s) for s in group) < config['cap']


def compose(rules, pool, crowns, reserved, focus, intensity, recent, prior_challenges=(), underway=()):
    selected = list(reserved)
    desired = quotas(min(CONFIG['weekly_slots'], len({s['chart'] for s in pool + selected})), intensity)
    preferred = CONFIG['focus'][focus]
    recent_counts = Counter((chart, category) for chart, category in recent)
    challenges = set(prior_challenges)
    harder_charts = {s['chart'] for s in pool if level(s) != 'daily'}

    def pick(tier):
        used = Counter(s['category'] for s in selected)
        behaviors = Counter(behavior(s) for s in selected)
        families = {s.get('family') or s['chart'] for s in selected}
        def rank(s):
            weight = CONFIG['weights']['default' if not preferred else
                                       'preferred' if behavior(s) == preferred else 'other']
            return (goal_key(s) in underway,
                    (s.get('family') or s['chart']) not in families,
                    -recent_counts[s['chart'], s['category']],
                    weight / (1 + 0.18 * behaviors[behavior(s)] + 0.12 * used[s['category']]),
                    tier != 'daily' or s['chart'] not in harder_charts,
                    s['category'] != 'commission')
        choices = [s for s in pool if level(s) == tier and fits(rules, s, selected, crowns)
                   and (tier != 'stretch' or goal_key(s) in challenges
                        or len(challenges) < CONFIG['challenge_limit'])]
        if not choices:
            return False
        chosen = max(choices, key=rank)
        selected.append(chosen)
        if tier == 'stretch':
            challenges.add(goal_key(chosen))
        return True

    counts = Counter(level(s) for s in selected)
    room = sum(desired.values()) - len(selected)
    # Secure the daily minimum, then fill the scarce harder slots before
    # allowing their charts to be used for a replay.
    if room > 0 and not counts['daily'] and pick('daily'):
        room -= 1
        counts['daily'] += 1
    for i in (2, 1, 0):
        tier = LEVELS[i]
        for _ in range(min(room, max(0, desired[tier] - counts[tier]))):
            for substitute in reversed(LEVELS[:i+1]):
                if pick(substitute):
                    room -= 1
                    # Lower-tier fallback consumes the unavailable higher slot.
                    break
    return selected, desired
