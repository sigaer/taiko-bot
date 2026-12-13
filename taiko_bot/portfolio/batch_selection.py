"""Select slots from an already scored, immutable pool."""
from collections import Counter
from itertools import groupby, permutations

from .contracts import QUOTAS
from .pb_targets import BALANCED, VARIANTS as PB_VARIANTS
from .display_capacity import BASE_LIMIT as DISPLAY_LIMIT, VERSION as DISPLAY_VERSION
from . import practice_intensity, practice_preferences


def readiness(action):
    b4 = action['evidence'].get('b4')
    return b4['actionability']['readiness'] if b4 else None


def _band(action):
    return (action['evidence'].get('details', {}).get('flagChallengeFit') or {}).get('band')


def _balanced(candidates, quota, *, fill_classified=False):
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
    if fill_classified and len(selected) < quota:
        # A receives only its compose_priority subset. Independently classified
        # B goals can fill a real slot even when there is no matching A reserve.
        for action in candidates:
            classification = action['evidence'].get('details', {}).get('classification') or {}
            if (available(action) and readiness(action) == 'reasonable_stretch'
                    and classification.get('group') == 'B' and classification.get('reason')
                    and classification.get('contractRef')):
                selected.append(action)
                families.add(action['family'])
                stretch_count += stretch_fit(action)
                if len(selected) == quota:
                    break
    ids = {action['actionId'] for action in selected}
    return [action for action in candidates if action['actionId'] in ids]


def select(pool, invalidated):
    candidates = [a for a in pool if a['actionId'] not in invalidated and a['kind'] not in PB_VARIANTS]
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


def _display_group(module, rows, previous, r3, quota=DISPLAY_LIMIT):
    selected = _balanced(rows, quota, fill_classified=r3)
    if module != 'flag' or not selected or any(a['stars'] > 8 for a in selected):
        return selected
    # The full ten may all be easy even though the same frozen reserve has
    # assessed growth opportunities. Keep quota, readiness and rotation intact.
    stronger = [a for a in rows if a['family'] not in previous and a['stars'] > 8
                and _band(a) in ('Growth', 'Stretch')]
    if stronger:
        promoted = {a['actionId'] for a in stronger}
        alternate = _balanced(_flag_order(stronger) + [a for a in rows if a['actionId'] not in promoted],
                              quota, fill_classified=r3)
        if (len(alternate) >= len(selected) and
                sum(a['family'] in previous for a in alternate) <= sum(a['family'] in previous for a in selected)):
            return alternate
    return selected


def _same_score_opportunities(choices):
    badges = {(a['chart_id'], a['target']): a for a in choices['flag']}
    def strength(action):
        return {None: 0, 'reasonable_stretch': 1, 'ready_now': 2}.get(readiness(action), -1)
    matched = set()
    for pb in choices['pb']:
        badge = badges.get((pb['chart_id'], pb['target']))
        if badge is None or strength(badge) < strength(pb):
            continue
        # The badge must attest this specific next step and the same score line.
        d = badge['evidence']['details']
        rank = d.get('observedRank')
        if type(rank) is int and d.get('targetRank') == rank + 1 and d.get('scoreline') == pb['target']:
            matched.add(pb['actionId'])
    return matched


def select_display(pool, state):
    """Choose distinct songs for this view without modifying the frozen full slate."""
    preferred = set(state['activeIds'])
    excluded = set(state['invalidated'])
    last = state.get('lastShown', {})
    preferences = state.get('practicePreferences', practice_preferences.DEFAULT)
    customized = preferences != practice_preferences.DEFAULT
    quotas = practice_preferences.limits(preferences, DISPLAY_LIMIT)

    def priority(a):
        return last.get(a['family'], -1), a['actionId'] not in preferred

    alternatives = [a for a in pool if a['kind'] in PB_VARIANTS and a['actionId'] not in excluded
                    and a.get('pbBaseId') not in excluded]
    choices = {}
    for module in QUOTAS:
        rows = sorted((a for a in pool if a['module'] == module and a['kind'] not in PB_VARIANTS
                       and a['actionId'] not in excluded),
                      key=priority)
        if module == 'flag':
            rows = [a for _, tier in groupby(rows, priority) for a in _flag_order(list(tier))]
        choices[module] = practice_preferences.order(rows, preferences, last)

    # Try another module allocation order only when shared families cost a slot
    # or force a repeat. There are just four modules (at most 24 orders).
    previous_ids = set(state.get('displayIds', ()))
    previous = {a['family'] for a in pool if a['actionId'] in previous_ids}
    from .policy import R3
    r3 = state.get('policyVersion') == R3
    shared_scores = _same_score_opportunities(choices) if r3 else set()
    best, best_score = [], (-1, 0, 0)
    for order in permutations(QUOTAS):
        used, groups = set(), {}
        for module in order:
            rows = [a for a in choices[module] if a['family'] not in used]
            groups[module] = _display_group(module, rows, previous, r3, quotas[module])
            used.update(a['family'] for a in groups[module])
        score = len(used), -len(used & previous), -sum(a['actionId'] in shared_scores for a in groups['pb'])
        if score > best_score:
            best = [a for m in QUOTAS for a in groups[m]]
            best_score = score
        if score == (sum(quotas.values()), 0, 0):
            break

    def admitted(group):
        return len(_balanced(group, len(group), fill_classified=r3)) == len(group)

    variants = dict(choices, pb=choices['pb'] + alternatives)
    if alternatives and r3:
        shared_scores = _same_score_opportunities(variants)
    best = practice_intensity.adjust(best, variants, preferences['intensity'], last, previous,
                                     shared_scores, admitted)
    display = state.get('displayPolicy') or {}
    if not customized and r3 and display.get('version') == DISPLAY_VERSION and display.get('limit') in (5, 6):
        extended = _extend(best, choices, previous, shared_scores, display['limit'])
        # Only the default balanced view has extra seats. Keep the first pass
        # intact, including fallbacks that guard the cross-chart ordering.
        first = {a['actionId'] for a in best}
        centers = {a['pbBaseId']: a for a in alternatives
                   if a['kind'] == BALANCED and a['actionId'] not in shared_scores}
        return [centers.get(a['actionId'], a) if a['actionId'] not in first else a for a in extended]
    return best


def _extend(base, choices, previous, shared_scores, limit):
    """Allocate the extra seats without moving or replacing any first-pass card."""
    occupied = {a['family'] for a in base}
    groups = {m: [a for a in base if a['module'] == m] for m in QUOTAS}
    reserves = {m: [a for a in rows if a['family'] not in occupied
                    and readiness(a) in (None, 'ready_now', 'reasonable_stretch')]
                for m, rows in choices.items()}
    vacancies = {m: min(limit, QUOTAS[m]) - len(groups[m]) for m in QUOTAS}
    modules = [m for m in QUOTAS if vacancies[m] and reserves[m]]
    maximum = sum(min(vacancies[m], len({a['family'] for a in reserves[m]})) for m in modules)
    best, best_score = {}, (-1, 0, 0)
    for order in permutations(modules):
        used, extra = set(), {}
        for m in order:
            added = extra[m] = []
            stretch = sum(_band(a) == 'Stretch' for a in groups[m]) if m == 'flag' else 0
            for a in reserves[m]:
                family = a['family']
                is_stretch = m == 'flag' and _band(a) == 'Stretch'
                if family in used or (is_stretch and stretch >= 2):
                    continue
                if readiness(a) == 'reasonable_stretch':
                    classification = a['evidence'].get('details', {}).get('classification') or {}
                    if not (classification.get('group') == 'B' and classification.get('reason')
                            and classification.get('contractRef')):
                        balance = sum((readiness(r) == 'ready_now') - (readiness(r) == 'reasonable_stretch')
                                      for r in groups[m] + added)
                        if balance < 1:
                            continue
                added.append(a)
                used.add(family)
                stretch += is_stretch
                if len(added) == vacancies[m]:
                    break
        score = len(used), -len(used & previous), -sum(a['actionId'] in shared_scores for a in extra.get('pb', ()))
        if score > best_score:
            best, best_score = extra, score
        if score == (maximum, 0, 0):
            break
    return [a for m in QUOTAS for a in groups[m] + best.get(m, [])]


def visible_tiers(actions):
    """Bind A to the B4 result for the actual displayed subset of each module."""
    from taiko_bot.recommendation_pilot.actionability import compose_priority

    tiers = {}
    for module in QUOTAS:
        rows = []
        for action in actions:
            if action['module'] != module:
                continue
            evidence = action['evidence']
            key = action['actionId']
            classification = evidence.get('details', {}).get('classification') or {}
            tier = classification.get('group')
            # The generating module supplies non-A training/exploration semantics.
            # Leave legacy unclassified actions unknown for historical comparisons.
            if action['kind'] == 'explore_chart':
                tiers[key] = 'D'
            elif tier in ('B', 'C', 'D') and classification.get('contractRef') and classification.get('reason'):
                tiers[key] = tier
            else:
                tiers[key] = None
            b4 = evidence.get('b4') or {}
            scope = b4.get('action') or {}
            if (scope.get('canonicalChartId') != action['chart_id']
                    or module in ('pb', 'flag') and scope.get('target_score') != action['target']):
                continue
            rows.append(dict(b4, portfolioActionId=key))
        for row in compose_priority(rows, limit=len(rows)):
            tiers[row['portfolioActionId']] = 'A'
    return tiers
