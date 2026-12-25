"""A rebuildable index of just the original target ids, never a second practice plan.

`reach` is the one place that says how realistic a goal is. It only reads what the
recommendation froze on the card: `readiness` (its own verdict on this very target),
`target` and `challenge` (a higher score it verified separately), against the current
record. It never predicts a score.
"""
from collections import defaultdict
import json

from taiko_bot import goal_levels
from . import evidence, goal_rewards
from .ledger import encode

PER_LEVEL = 8
NEAR = 5_000
# LONG is backed by a prediction but a large step away. FAR is neither. SPENT has nothing left to earn.
CLOSE, READY, STRETCH, OPEN, LONG, FAR, SPENT = range(7)
CROWNS = ('clear', 'full_combo', 'dondaful_combo')
CROWN_COUNTS = tuple(kind + '_cnt' for kind in CROWNS)


def lane(spec, item):
    """The kinds of practice that must not crowd each other out."""
    if spec['category'] == 'discovery' or not item['record'].get('stage_cnt'):
        return 'new'
    action = spec['action']
    return action['kind'] if action['module'] == 'crown' else 'score' if action['module'] in ('pb', 'flag') else 'specialist'


def _line(action, score, line, fresh):
    gap = line - score
    if gap <= 0:
        return SPENT
    ready = action.get('readiness') if fresh else None
    backed = (READY if ready == 'ready_now' else STRETCH) if ready and line <= action['target'] else (
        STRETCH if ready and line <= (action.get('challenge') or 0) else None)
    left = max(line, goal_levels.FULL_SCORE) - score
    # Points get dearer near the ceiling: a short gap must also be a small part of what is left.
    if gap <= NEAR and (backed is not None or 4 * gap <= left):
        return CLOSE
    # An ordinary pass leaves two fifths of the remaining points to gold (rounded up to
    # a hundred). A longer step than that is not a next goal, only a distant one.
    if 5 * gap > 2 * left + 500:
        return FAR if backed is None else LONG
    return OPEN if backed is None else backed


def reach(spec, item, *, gold, fresh=True):
    """How realistic the ordinary pass, or gold, is from this verified observation."""
    action, record = spec['action'], item['record']
    module, score = action['module'], record.get('high_score')
    if spec['category'] == 'discovery':
        return OPEN
    if module in ('pb', 'flag'):
        line = goal_levels.gold_score(action) if gold else action.get('target')
        if type(line) is not int or type(score) is not int:
            return SPENT
        if module == 'flag' and score >= line:
            return OPEN  # The points are there, the badge is not.
        return _line(action, score, line, fresh)
    if module == 'crown':
        stage, wanted = evidence.crown_stage(item), CROWNS.index(action['kind']) + 1
        if stage is None:
            return SPENT
        ready = {'ready_now': READY, 'reasonable_stretch': STRETCH}.get(action.get('readiness')) if fresh else None
        result = ready if ready is not None else FAR if wanted - stage > 1 else OPEN
        badge = goal_levels.CROWN_BADGES.get(action['kind'], 0)
        return max(result, OPEN) if gold and (record.get('best_score_rank') or 0) < badge else result
    # A specialist stage describes the load of the chart, not a predicted result.
    return FAR if gold and type(score) is int and score >= goal_levels.FULL_SCORE else OPEN


def _entries(target, item):
    spec, passed = target['spec'], target['status'] == 'completed'
    if not item or not evidence._complete_counters(item):
        return  # Nothing can be claimed about it, so it takes no seat.
    if passed and goal_rewards.standing(spec, item):
        yield lane(spec, item), (SPENT, 0, -target['id'])
        return
    points = spec['action']['module'] in ('pb', 'flag') and spec['category'] != 'discovery'
    # Close gold and a close ordinary pass are different questions, so both keep their own queue.
    for name, gold in ((lane(spec, item), passed), *([('gold', True)] if points else ())):
        line = goal_levels.gold_score(spec['action']) if gold else spec['action'].get('target')
        gap = max(0, line - item['record']['high_score']) if points and line else 0
        yield name, (reach(spec, item, gold=gold), gap, -target['id'])


def refresh(conn, player, by_chart, latest):
    """Rank every open goal settlement just checked, including old ones after rotation.

    `latest` only holds charts settlement had to capture again. The stored observations
    cover all of them and were brought up to date a moment ago, so rank from those.
    """
    latest = dict(latest, **{chart: json.loads(raw) for chart, raw in conn.execute(
        'SELECT chart,observation FROM practice_observation WHERE player=?', (player,)) if chart in by_chart})
    levels = {level: defaultdict(dict) for level in goal_levels.LEVELS}
    for chart, targets in by_chart.items():
        for target in targets:
            spec = target['spec']
            if (target.get('gold') or not spec.get('action') or not goal_rewards.counts(spec)
                    or target.get('legacy_id') is not None):
                continue
            for name, rank in _entries(target, latest.get(chart)):
                queue = levels[goal_rewards.level(spec)][name]
                queue[chart] = min(rank, queue.get(chart, rank))
    ids = []
    for queues in levels.values():
        # Take the best of every kind before the second of any. Distant goals only fill what is left.
        order = sorted((rank[0] >= FAR, turn, rank) for queue in queues.values()
                       for turn, rank in enumerate(sorted(queue.values())))
        ids.extend(tuple(dict.fromkeys(-rank[2] for _, _, rank in order))[:PER_LEVEL])
    conn.execute('INSERT INTO makina_goal_hint(player,choices) VALUES(?,?) ON CONFLICT(player) '
                 'DO UPDATE SET choices=excluded.choices', (player, encode(ids)))


def read(conn, player):
    result = conn.execute('SELECT choices FROM makina_goal_hint WHERE player=?', (player,)).fetchone()
    if result:
        return tuple(json.loads(result[0]))[:len(goal_levels.LEVELS) * PER_LEVEL]
    # An existing, already synchronized v1 ledger can serve the first home
    # immediately. Its next normal settlement builds the per-level shortlist.
    return tuple(i for i, in conn.execute(
        'SELECT id FROM practice_target WHERE player=? ORDER BY id DESC LIMIT ?',
        (player, 2 * len(goal_levels.LEVELS) * PER_LEVEL)))
