"""A rebuildable index of just the original target ids, never a second practice plan."""
from heapq import nsmallest
import json

from taiko_bot import goal_levels
from . import goal_rewards
from .ledger import encode

PER_LEVEL = 8


def _rank(target, observation):
    spec = target['spec']
    action = spec.get('action') or {}
    score = (observation or {}).get('record', {}).get('high_score')
    complete = target['status'] == 'completed'
    line = goal_levels.gold_score(action) if complete else action.get('target')
    if action.get('module') in ('pb', 'flag') and type(line) is int and type(score) is int and score < line:
        return (0, line - score, -target['id'])
    return (2 if complete else 1, 0, -target['id'])


def refresh(conn, player, by_chart, latest):
    """Reuse charts already examined by settlement, including old goals after rotation."""
    buckets = {level: {} for level in goal_levels.LEVELS}
    for chart, targets in by_chart.items():
        for target in targets:
            spec = target['spec']
            if target.get('gold') or not goal_rewards.counts(spec) or target.get('legacy_id') is not None:
                continue
            bucket = buckets[goal_rewards.level(spec)]
            rank = _rank(target, latest.get(chart))
            if chart not in bucket or rank < bucket[chart]:
                bucket[chart] = rank
    ids = [-key[2] for bucket in buckets.values() for key in nsmallest(PER_LEVEL, bucket.values())]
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
