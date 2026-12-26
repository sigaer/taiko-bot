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
from . import evidence, goal_rewards, practice_progress
from .ledger import encode
from .shared_experience_evidence import verify
from .shared_experience_query import _PERSONAL, _history, _ids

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
    """Require a verified breakthrough within the last five attempts.

    The caller already proved five attempts against the signed baseline.
    A later metadata edit may change the totals but cannot prove a gain.
    Use indexed, grouped seeks for the three actual types of improvement;
    no need to read the intervening unchanged plays. Older evidence
    restored out of order keeps its original stage and counter epoch.
    """
    stalled = set(charts)
    if not charts:
        return stalled
    player = grant.player_id
    probes = tuple((kind, 'DESC', REST_TRIES) for kind in ('growth-pb', 'growth-flag', 'growth-crown'))
    cursors = dict.fromkeys(charts, 2**63 - 1)
    for selection, args in _history(conn, player, cursors, probes, 'id'):
        query = _PERSONAL + _ids(conn, selection) + ' ORDER BY e.id DESC'
        for row in conn.execute(query, (player, *args)):
            chart = row['chart']
            if chart not in stalled:
                continue
            fact = verify(row, conn=conn, grant=grant, now=now)
            current = observed[chart]
            if (fact and evidence._same_player(fact.current, current)
                    and current.get('counterResetSequence', 0) < fact.current['sequence'] <= current['sequence']
                    and 0 <= current['record']['stage_cnt'] - fact.current['record']['stage_cnt'] < REST_TRIES):
                stalled.remove(chart)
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


def measurement(row, spec, baseline, current, grant, now):
    """Use the same eligible score pair before ranking and before display.

    A reset or a conflicting PB cannot take a seat, even if its raw score
    is very close. Display still checks the live source and delivery.
    """
    if not (baseline and current and current['publication'] == grant.publication_id
            and current['sequence'] == grant.sequence and current['chart'] == spec['chart']
            and evidence._same_player(baseline, current) and evidence._complete_counters(baseline)
            and evidence._complete_counters(current) and evidence.source_time(current['syncedAt']).timestamp() <= now
            and current.get('counterResetSequence', 0) <= baseline['sequence']
            and source_interval_delta(baseline, current, grant.player_id) is not None):
        return None
    passed = row['status'] == 'completed'
    values = practice_progress.projection(dict(row, spec=spec, baseline=baseline, observation=current),
                                          publication=grant.publication_id, grant=grant)
    kind = spec['category']
    module = (spec.get('predicate') or {}).get('module')
    reading, score = values['current'], evidence.goal_measurement(spec, current, 'high_score')
    if kind == 'discovery':
        if not passed and not evidence.known_unplayed(current):
            return None
    elif module in ('pb', 'flag', 'crown'):
        if values['met'] is not passed:
            return None
    elif kind != 'specialist' or score is None:
        return None
    if passed and (goal_rewards.standing(spec, current) or kind == 'discovery' and not current['record']['stage_cnt']):
        return None
    line = goal_levels.gold_score(spec['action'])
    if module in ('flag', 'pb') and (line is None or score is None):
        return None
    ordinary_gap = None
    if module == 'pb' and not passed:
        ordinary_gap = spec['predicate']['lifecycle']['threshold'] - score
        if ordinary_gap <= 0:
            return None
    return reading, score, line, ordinary_gap


def _entries(target, item, *, fresh, grant, now):
    spec, passed = target['spec'], target['status'] == 'completed'
    baseline = json.loads(target['baseline']) if target.get('baseline') else None
    if grant is not None:
        if measurement(target, spec, baseline, item, grant, now) is None:
            return
    elif not item or not evidence._complete_counters(item) or passed and goal_rewards.standing(spec, item):
        return
    paused = check_recent = False
    if baseline and item['record']['stage_cnt'] >= REST_TRIES:
        before, after = baseline['record'], item['record']
        tries = after['stage_cnt'] - before['stage_cnt']
        paused = tries >= REST_TRIES and not gained(before, after)
        check_recent = tries >= REST_TRIES and not paused
    points = spec['action']['module'] in ('pb', 'flag') and spec['category'] != 'discovery'
    # Close gold and a close ordinary pass are different questions, so both keep their own queue.
    for name, gold in ((lane(spec, item), passed), *([('gold', True)] if points else ())):
        line = goal_levels.gold_score(spec['action']) if gold else spec['action'].get('target')
        gap = max(0, line - item['record']['high_score']) if points and line else 0
        distance = reach(spec, item, gold=gold, fresh=fresh)
        if distance != SPENT:
            expires = (name != 'gold' and fresh and distance < LONG
                       and reach(spec, item, gold=gold, fresh=False) >= LONG)
            yield name, check_recent, (paused or distance >= LONG, distance, gap, -target['id']), expires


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


def _keep_available(picked, stable, check):
    """A prediction can expire without a new Publication to rebuild the list.

    Keep one offer that remains usable on its own evidence. Only displace
    a candidate if there is no room and no such offer is already present.
    """
    options = _front(stable, True, check)
    live = [-rank[-1] for rank in options if not rank[0]]
    if live and set(live).isdisjoint(picked):
        picked[PER_LEVEL - 1:] = live[:1]


def refresh(conn, player, by_chart, latest, *, now=None, catalog=None, grant=None):
    """Rank every open goal settlement just checked, including old ones after rotation.

    Rank from the advanced observations, including counter resets and
    contradictory score clocks. Fill any missing cursor in bounded pages.
    """
    latest = dict(latest)
    needed = [chart for chart in by_chart if chart not in latest]
    for offset in range(0, len(needed), 256):
        part = needed[offset:offset + 256]
        rows = conn.execute('SELECT chart,observation FROM practice_observation WHERE player=? AND chart IN ('
                            + ','.join('?' for _ in part) + ')', (player, *part))
        latest.update((chart, json.loads(raw)) for chart, raw in rows)
    levels = {level: defaultdict(dict) for level in goal_levels.LEVELS}
    stable, expiring = defaultdict(dict), set()
    for chart, targets in by_chart.items():
        for target in targets:
            spec = target['spec']
            if (target.get('gold') or not spec.get('action') or not goal_rewards.counts(spec)
                    or target.get('legacy_id') is not None):
                continue
            fresh = fresh_prediction(spec, target.get('started_at'), now, catalog)
            level = goal_rewards.level(spec)
            for name, probe, rank, expires in _entries(target, latest.get(chart), fresh=fresh, grant=grant, now=now):
                queue = levels[level][name]
                key = chart, probe
                queue[key] = min(rank, queue.get(key, rank))
                if expires:
                    expiring.add(target['id'])
                elif name != 'gold' and not rank[0]:
                    stable[level][key] = min(rank, stable[level].get(key, rank))
    checked, stalled = set(), set()

    def check(charts):
        if grant is not None and (missing := charts - checked):
            stalled.update(recent_stalls(conn, grant, now, latest, missing))
            checked.update(missing)
        return stalled

    ids = []
    for level, queues in levels.items():
        # Take the best of every kind before the second of any. Distant goals only fill what is left.
        full = len({rank[-1] for group in queues.values() for rank in group.values()}) > PER_LEVEL
        order = sorted((rank[0], turn, rank) for queue in queues.values()
                       for turn, rank in enumerate(_front(queue, full, check)))
        picked = list(dict.fromkeys(-rank[-1] for _, _, rank in order))[:PER_LEVEL]
        if expiring.intersection(picked):
            _keep_available(picked, stable[level], check)
        ids.extend(picked)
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
