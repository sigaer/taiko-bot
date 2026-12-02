"""Freeze only issued goals; retain deterministic alternatives outside the weekly budget."""
from collections import Counter
import json

from .economy import Task, evaluate_week


def task(spec):
    return Task(spec['category'], spec['chart'], spec['kind'], spec.get('before'), spec.get('after'),
                spec.get('behavior_category'))


def nominal(rules, spec):
    config = rules['categories'][spec['category']]
    if spec['category'] == 'crown':
        stages = config['cumulative']
        return stages[spec['after']] - stages[spec['before']]
    return config['rewards'][spec['kind']]


def compatible(spec, selected):
    """One base track per song family. PB and FLAG on one chart share their ceiling."""
    value = task(spec)
    family = spec.get('family') or value.chart
    for other in selected:
        other_task = task(other)
        if value == other_task:
            return False
        if family != (other.get('family') or other_task.chart) and value.chart != other_task.chart:
            continue
        if 'commission' in (value.category, other_task.category):
            behavior = value.behavior_category or value.category
            other_behavior = other_task.behavior_category or other_task.category
            if (value.category == other_task.category or value.chart != other_task.chart
                    or behavior != other_behavior):
                return False
            continue
        if (value.category == other_task.category == 'score_growth' and value.chart == other_task.chart
                and value.kind != other_task.kind):
            continue
        return False
    return True


def available(spec, crowns):
    if (spec.get('behavior_category') or spec['category']) != 'crown':
        return True
    return type(spec.get('after')) is int and crowns.get(spec['chart'], 0) < spec['after']


def _first_slots(groups):
    # At most five base tracks compete for a first song family. Relocating one
    # earlier pick makes the full set available on small, overlapping catalogs.
    by_family = {}

    def place(category, visited):
        for spec in groups[category]:
            family = spec.get('family') or spec['chart']
            if family in visited:
                continue
            visited.add(family)
            previous = by_family.get(family)
            if previous is None or place(previous['category'], visited):
                by_family[family] = spec
                return True
        return False

    for category in sorted(groups, key=lambda group: len(groups[group])):
        if category != 'commission':
            place(category, set())
    return list(by_family.values())


def select(rules, pool, crowns, *, reserved=()):
    groups = {category: [] for category in rules['categories']}
    for spec in pool:
        if available(spec, crowns) and all(compatible(spec, [old]) for old in reserved):
            groups[spec['category']].append(spec)
    selected = list(reserved) if reserved else _first_slots(groups)
    used = Counter(item['category'] for item in selected)
    used.update((item['category'], item['kind']) for item in selected)
    # Give scarce categories a slot before using more targets for a common category.
    order = sorted(groups, key=lambda group: len(groups[group]))
    while True:
        added = False
        for category in order:
            config = rules['categories'][category]
            for spec in groups[category]:
                kind = spec['kind']
                if used[category] >= config.get('limit', config['cap']):
                    break
                if used[category, kind] >= config.get('limits', {}).get(kind, config['cap']):
                    continue
                if not compatible(spec, selected):
                    continue
                if category in ('crown', 'score_growth'):
                    existing = [task(item) for item in selected if item['category'] == category]
                    current = evaluate_week(rules, existing, [], crowns.copy())['raw_cap']
                    projected = evaluate_week(rules, existing + [task(spec)], [], crowns.copy())['raw_cap']
                    linked_pb = (category == 'score_growth' and kind == 'pb'
                                 and any(row.chart == spec['chart'] and row.kind == 'flag' for row in existing))
                    if current >= projected and not linked_pb:
                        continue
                selected.append(spec)
                used[category] += 1
                used[category, kind] += 1
                added = True
                break
        if not added:
            return selected


def missions(conn, player, week):
    result = []
    for row in conn.execute('SELECT * FROM mission WHERE player=? AND week=? ORDER BY id', (player, week)):
        item = dict(row)
        item['spec'] = json.loads(item['spec'])
        result.append(item)
    return result


def value_cycle(cycle, rows):
    rules = json.loads(cycle['rules'])
    seen = json.loads(cycle['starting_crowns'])
    # Replacements preserve both reward value and underlying behavior. Keep the
    # final issued target in its slot. System removals still count at issue time.
    rows = [row for row in rows if row['status'] != 'replaced']
    issued = [task(row['spec']) for row in rows]
    completed = [task(row['spec']) for row in rows if row['status'] == 'completed']
    invalid = [task(row['spec']) for row in rows if row['status'] == 'invalid']
    return evaluate_week(rules, issued, completed, seen, invalidated=invalid)


def replacement(cycle, rows, lost, pool, crowns):
    rules = json.loads(cycle['rules'])
    spec = lost['spec']
    current_cap = value_cycle(cycle, rows)['raw_cap']
    # Previously offered goals cannot become new offers in this cycle.
    reserved = [row['spec'] for row in rows if row['id'] != lost['id']]
    previous = {task(row['spec']) for row in rows}
    for alternate in pool:
        if (alternate['category'] != spec['category'] or
                alternate.get('behavior_category') != spec.get('behavior_category') or
                task(alternate) in previous or not available(alternate, crowns) or
                nominal(rules, alternate) != nominal(rules, spec) or not compatible(alternate, reserved)):
            continue
        proposed = [{**row, 'spec': alternate} if row['id'] == lost['id'] else row for row in rows]
        if value_cycle(cycle, proposed)['raw_cap'] == current_cap:
            return alternate
    return None
