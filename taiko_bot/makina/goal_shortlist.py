"""A rebuildable index of just the original target ids, never a second practice plan.

`reach` is the one place that says how realistic a goal is. It only reads what the
recommendation froze on the card: `readiness` (its own verdict on this very target),
`target` and `challenge` (a higher score it verified separately), against the current
record. It never predicts a score.
"""
from collections import defaultdict
import json

from taiko_bot import goal_levels
from taiko_bot.portfolio.outcomes import source_interval_delta
from . import evidence, goal_rewards, practice_revision
from .ledger import encode
from .shared_experience_evidence import verify
from .shared_experience_query import _PERSONAL, _ids

PER_LEVEL = 8
NEAR = 5_000
MAX_STEP = 40_000  # Even on a low score, do not offer a jump larger than a typical gold step.
FRESH = 30 * 86_400
REST_TRIES = 5
# LONG is backed by a prediction but a large step away. FAR is neither. SPENT has nothing left to earn.
CLOSE, READY, STRETCH, OPEN, LONG, FAR, SPENT = range(7)
VERDICTS = {'ready_now': READY, 'reasonable_stretch': STRETCH}
CROWNS = ('clear', 'full_combo', 'dondaful_combo')
CROWN_COUNTS = tuple(kind + '_cnt' for kind in CROWNS)


def lane(spec, item):
    """The kinds of practice that must not crowd each other out."""
    if spec['category'] == 'discovery' or not item['record'].get('stage_cnt'):
        return 'new'
    action = spec['action']
    return action['kind'] if action['module'] == 'crown' else 'score' if action['module'] in ('pb', 'flag') else 'specialist'


def gained(before, after):
    """Another clear is practice. Only the first crown of its kind marks a new milestone."""
    return (any(after[key] > before[key] for key in ('high_score', 'best_score_rank'))
            or any(after[key] and not before[key] for key in CROWN_COUNTS))


def recent_stalls(conn, grant, now, observed, charts):
    """Five recent play edges can prove a pause even after an early PB."""
    if not charts:
        return set()
    probe = ('SELECT id FROM (SELECT id FROM practice_event p '
             "WHERE player=? AND chart=? AND kind='play' AND " + practice_revision.current('p') +
             " ORDER BY id DESC LIMIT ?) recent")
    args = [arg for chart in charts for arg in (grant.player_id, chart, REST_TRIES)]
    query = _PERSONAL + _ids(conn, ' UNION ALL '.join(probe for _ in charts))
    stalled = set()
    for row in conn.execute(query, (grant.player_id, *args)):
        chart = row['chart']
        if chart in stalled:
            continue
        fact = verify(row, conn=conn, grant=grant, now=now)
        if not fact or not evidence._complete_counters(fact.previous):
            continue
        before, current = fact.previous, observed[chart]
        if (evidence._same_player(before, current)
                and (source_interval_delta(before, current, grant.player_id) or 0) >= REST_TRIES
                and not gained(before['record'], current['record'])):
            stalled.add(chart)
    return stalled


def fresh_prediction(spec, started, now, catalog):
    """An old goal remains available. A late delivery or re-exposure never renews its prediction."""
    until = spec.get('predictionUntil')
    return (type(until) is int and type(started) is int and type(now) is int
            and started <= now <= min(until, started + FRESH)
            and bool(catalog) and catalog == spec['action'].get('catalogRevision'))


def _line(action, score, line, fresh):
    gap = line - score
    if gap <= 0:
        return SPENT
    ready = VERDICTS.get(action.get('readiness')) if fresh else None
    backed = ready if ready is not None and line <= action['target'] else (
        STRETCH if ready is not None and line <= (action.get('challenge') or 0) else None)
    left = max(line, goal_levels.FULL_SCORE) - score
    # A fresh prediction can support a small step up to half the remaining points.
    # No verdict makes e.g. the last thousand to a million an effortless next song.
    if gap <= NEAR and (2 if backed is not None else 4) * gap <= left:
        return CLOSE
    # Two fifths of the remaining points is the nominal size of a gold step.
    # Use that as a hard ceiling, even if the actual gold line is rounded up.
    if gap > MAX_STEP or 5 * gap > 2 * left:
        return FAR if backed is None else LONG
    return OPEN if backed is None else backed


def _reach(spec, item, gold, fresh):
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
        ready = VERDICTS.get(action.get('readiness')) if fresh else None
        if wanted - stage > 1:
            return LONG if ready is not None else FAR
        result = ready if ready is not None else OPEN
        badge = goal_levels.CROWN_BADGES.get(action['kind'], 0)
        return max(result, OPEN) if gold and (record.get('best_score_rank') or 0) < badge else result
    # A specialist stage describes the load of the chart, not a predicted result.
    return FAR if gold and type(score) is int and score >= goal_levels.FULL_SCORE else OPEN


def reach(spec, item, *, gold, fresh=True):
    """How realistic the ordinary pass, or gold, is from this verified observation."""
    result = _reach(spec, item, gold, fresh)
    record, action = item['record'], spec['action']
    # Some sources count crowns independently. Even their sum is small here.
    # Only hold back performance goals, never an invitation just to play a chart.
    if (result < LONG and (gold or spec['category'] != 'discovery' and action['module'] != 'specialist')
            and (action.get('stars') or 0) >= 9 and (record.get('stage_cnt') or 0) >= 12
            and 5 * sum(record.get(field) or 0 for field in CROWN_COUNTS) < record['stage_cnt']):
        return LONG if fresh and action.get('readiness') in VERDICTS else FAR
    return result


def _entries(target, item, *, fresh):
    spec, passed = target['spec'], target['status'] == 'completed'
    if not item or not evidence._complete_counters(item):
        return  # Nothing can be claimed about it, so it takes no seat.
    if passed and goal_rewards.standing(spec, item):
        return
    paused = check_recent = False
    if target.get('baseline') and item['record']['stage_cnt'] >= REST_TRIES:
        baseline = json.loads(target['baseline'])
        if baseline and evidence._complete_counters(baseline):
            before, after = baseline['record'], item['record']
            tries = after['stage_cnt'] - before['stage_cnt']
            paused = tries >= REST_TRIES and not gained(before, after)
            check_recent = tries > REST_TRIES and not paused
    points = spec['action']['module'] in ('pb', 'flag') and spec['category'] != 'discovery'
    # Close gold and a close ordinary pass are different questions, so both keep their own queue.
    for name, gold in ((lane(spec, item), passed), *([('gold', True)] if points else ())):
        line = goal_levels.gold_score(spec['action']) if gold else spec['action'].get('target')
        gap = max(0, line - item['record']['high_score']) if points and line else 0
        distance = reach(spec, item, gold=gold, fresh=fresh)
        if distance != SPENT:
            yield name, check_recent, (paused or distance >= LONG, distance, gap, -target['id'])


def _front(queue, full, check):
    """Only probe contenders that can displace another target.

    Scan in optimistic order. A probe can demote a goal but cannot improve
    its rank. After eight distinct daily charts nothing deeper in this lane
    can win a place. Different starts on the same chart can pause separately.
    """
    if not full and len(queue) == len({chart for chart, _ in queue}):
        return sorted(queue.values())
    ordered = sorted((rank, chart, probe) for (chart, probe), rank in queue.items())
    best, daily = {}, set()
    for offset in range(0, len(ordered), PER_LEVEL):
        group = ordered[offset:offset + PER_LEVEL]
        stalled = check({chart for rank, chart, probe in group if probe and not rank[0]})
        for rank, chart, probe in group:
            if probe and chart in stalled:
                rank = (True, *rank[1:])
            best[chart] = min(rank, best.get(chart, rank))
            if not rank[0]:
                daily.add(chart)
        if len(daily) >= PER_LEVEL:
            break
    return sorted(best.values())[:PER_LEVEL]


def refresh(conn, player, by_chart, latest, *, now=None, catalog=None, grant=None):
    """Rank every open goal settlement just checked, including old ones after rotation.

    `latest` only holds charts settlement had to capture again. The stored observations
    cover all of them and were brought up to date a moment ago, so rank from those.
    """
    latest = dict(latest)
    needed = [chart for chart in by_chart if chart not in latest]
    for offset in range(0, len(needed), 256):
        part = needed[offset:offset + 256]
        rows = conn.execute('SELECT chart,observation FROM practice_observation WHERE player=? AND chart IN ('
                            + ','.join('?' for _ in part) + ')', (player, *part))
        latest.update((chart, json.loads(raw)) for chart, raw in rows)
    levels = {level: defaultdict(dict) for level in goal_levels.LEVELS}
    for chart, targets in by_chart.items():
        for target in targets:
            spec = target['spec']
            if (target.get('gold') or not spec.get('action') or not goal_rewards.counts(spec)
                    or target.get('legacy_id') is not None):
                continue
            fresh = fresh_prediction(spec, target.get('started_at'), now, catalog)
            for name, probe, rank in _entries(target, latest.get(chart), fresh=fresh):
                queue = levels[goal_rewards.level(spec)][name]
                key = chart, probe
                queue[key] = min(rank, queue.get(key, rank))
    checked, stalled = set(), set()

    def check(charts):
        if grant is not None and (missing := charts - checked):
            stalled.update(recent_stalls(conn, grant, now, latest, missing))
            checked.update(missing)
        return stalled

    ids = []
    for queues in levels.values():
        # Take the best of every kind before the second of any. Distant goals only fill what is left.
        full = len({rank[-1] for group in queues.values() for rank in group.values()}) > PER_LEVEL
        order = sorted((rank[0], turn, rank) for queue in queues.values()
                       for turn, rank in enumerate(_front(queue, full, check)))
        ids.extend(tuple(dict.fromkeys(-rank[-1] for _, _, rank in order))[:PER_LEVEL])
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
