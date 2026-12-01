"""Select slots from an already scored, immutable pool."""
from collections import Counter

from .contracts import QUOTAS


def readiness(action):
    b4 = action['evidence'].get('b4')
    return b4['actionability']['readiness'] if b4 else None


def _balanced(candidates, quota):
    # FLAG challenge is a separate fit classification from B4 readiness.
    def stretch_fit(action):
        details = action['evidence'].get('details', {})
        return action['module'] == 'flag' and (details.get('flagChallengeFit') or {}).get('band') == 'Stretch'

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


def select(pool, state):
    excluded = set(state['invalidated'])
    by_id = {a['actionId']: a for a in pool}
    current_charts = {by_id[k]['chart_id'] for k in state['activeIds']}
    candidates = sorted((a for a in pool if a['actionId'] not in excluded
                         and a['chart_id'] not in current_charts),
                        key=lambda a: state['lastSelected'].get(a['chart_id'], -1))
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
