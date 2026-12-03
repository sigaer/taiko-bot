"""Freeze only issued goals; retain deterministic alternatives outside the weekly budget."""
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


def available(spec, crowns):
    if (spec.get('behavior_category') or spec['category']) != 'crown':
        return True
    return type(spec.get('after')) is int and crowns.get(spec['chart'], 0) < spec['after']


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
    active = {task(row['spec']) for row in rows if row['status'] != 'invalid'}
    invalid = {task(row['spec']) for row in rows if row['status'] == 'invalid'} - active
    return evaluate_week(rules, issued, completed, seen, invalidated=invalid)
