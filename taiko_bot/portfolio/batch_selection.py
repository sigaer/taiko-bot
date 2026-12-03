"""Select slots from an already scored, immutable pool."""
from collections import Counter
from itertools import groupby, permutations

from .contracts import QUOTAS

DISPLAY_LIMIT = 4


def readiness(action):
    b4 = action['evidence'].get('b4')
    return b4['actionability']['readiness'] if b4 else None


def _band(action):
    return (action['evidence'].get('details', {}).get('flagChallengeFit') or {}).get('band')


def _balanced(candidates, quota):
    # FLAG challenge is a separate fit classification from B4 readiness.
    def stretch_fit(action):
        return action['module'] == 'flag' and _band(action) == 'Stretch'

    selected, families = [], set()
    stretch_count = 0

    def available(action):
        return action['family'] not in families and (not stretch_fit(action) or stretch_count < 2)

    for action in candidates:
        if available(action) and readiness(action) in (None, 'ready_now', 'reasonable_stretch'):
            selected.append(action)
            families.add(action['family'])
            stretch_count += stretch_fit(action)
            if len(selected) == quota:
                break

    # Leave an already balanced slate exactly in the generator's order. When
    # needed, exchange its lowest-ranked stretch for an eligible reserve.
    balance = sum((readiness(a) == 'ready_now') - (readiness(a) == 'reasonable_stretch')
                  for a in selected)
    replacements = sorted((a for a in candidates if readiness(a) in ('ready_now', None)),
                          key=lambda a: readiness(a) != 'ready_now')
    for i in reversed(range(len(selected))):
        if balance >= 0:
            break
        outgoing = selected[i]
        if readiness(outgoing) != 'reasonable_stretch':
            continue
        families.remove(outgoing['family'])
        stretch_count -= stretch_fit(outgoing)
        balance += 1
        replacement = next((a for a in replacements if available(a)), None)
        if replacement is None:
            del selected[i]
        else:
            selected[i] = replacement
            families.add(replacement['family'])
            stretch_count += stretch_fit(replacement)
            balance += readiness(replacement) == 'ready_now'
    ids = {action['actionId'] for action in selected}
    return [action for action in candidates if action['actionId'] in ids]


def select(pool, invalidated):
    candidates = [a for a in pool if a['actionId'] not in invalidated]
    selected, pairs = [], set()
    for module, quota in QUOTAS.items():
        choices = [a for a in candidates if a['module'] == module and (a['chart_id'], a['kind']) not in pairs]
        batch = _balanced(choices, quota)
        selected.extend(batch)
        pairs.update((a['chart_id'], a['kind']) for a in batch)
    return selected


def shortfalls(actions):
    counts = Counter(a['module'] for a in actions)
    return {key: quota - counts[key] for key, quota in QUOTAS.items()}


def _flag_order(rows):
    # Three growth opportunities plus one supported stretch, when available.
    growth = [a for a in rows if _band(a) == 'Growth']
    growth.sort(key=lambda a: a['stars'] < 9)
    stretch = [a for a in rows if _band(a) == 'Stretch']
    other = [a for a in rows if _band(a) not in ('Growth', 'Stretch')]
    return growth[:3] + stretch[:1] + growth[3:] + other + stretch[1:]


def _display_group(module, rows, previous):
    selected = _balanced(rows, DISPLAY_LIMIT)
    if module != 'flag' or not selected or any(a['stars'] > 8 for a in selected):
        return selected
    # The full ten may all be easy even though the same frozen reserve has
    # assessed growth opportunities. Keep quota, readiness and rotation intact.
    stronger = [a for a in rows if a['family'] not in previous and a['stars'] > 8
                and _band(a) in ('Growth', 'Stretch')]
    if stronger:
        promoted = {a['actionId'] for a in stronger}
        alternate = _balanced(_flag_order(stronger) + [a for a in rows if a['actionId'] not in promoted],
                              DISPLAY_LIMIT)
        if (len(alternate) >= len(selected) and
                sum(a['family'] in previous for a in alternate) <= sum(a['family'] in previous for a in selected)):
            return alternate
    return selected


def select_display(pool, state):
    """Choose distinct songs for this view without modifying the frozen full slate."""
    preferred = set(state['activeIds'])
    excluded = set(state['invalidated'])
    last = state.get('lastShown', {})

    def priority(a):
        return last.get(a['family'], -1), a['actionId'] not in preferred

    choices = {}
    for module in QUOTAS:
        rows = sorted((a for a in pool if a['module'] == module and a['actionId'] not in excluded),
                      key=priority)
        if module == 'flag':
            rows = [a for _, tier in groupby(rows, priority) for a in _flag_order(list(tier))]
        choices[module] = rows

    # Try another module allocation order only when shared families cost a slot
    # or force a repeat. There are just four modules (at most 24 orders).
    previous_ids = set(state.get('displayIds', ()))
    previous = {a['family'] for a in pool if a['actionId'] in previous_ids}
    best, best_score = [], (-1, 0)
    for order in permutations(QUOTAS):
        used, groups = set(), {}
        for module in order:
            rows = [a for a in choices[module] if a['family'] not in used]
            groups[module] = _display_group(module, rows, previous)
            used.update(a['family'] for a in groups[module])
        score = len(used), -len(used & previous)
        if score > best_score:
            best = [a for m in QUOTAS for a in groups[m]]
            best_score = score
        if score == (DISPLAY_LIMIT * len(QUOTAS), 0):
            break
    return best
