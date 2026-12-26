"""Rebuildable distinct sets and cursors for immutable growth facts.

No score or reward rows live here. The calling writer owns both newly
appended facts and this projection. Loss of the account cursor causes one
bounded-memory replay, including older rows written by a rolled-back binary.
"""
from collections import Counter
import json

from . import (achievements, bond_catalog, continuous_history, first_delivery, goal_rewards, practice_revision,
               progress_buckets)
from .ledger import encode
from .views import level_progress

BATCH = 2048
DAY_LIMIT = 100
FAMILY = {'discovery': 'exploration', 'score_growth': 'score', 'replay': 'replay'}
CROWN = ('clear', 'fc', 'df')


def _upsert(size):
    values = ','.join(['(?,?,?,?)'] * size)
    return (f'INSERT INTO makina_progress(player,kind,name,value) VALUES{values} '
            'ON CONFLICT(player,kind,name) DO UPDATE SET value=excluded.value')


UPSERT = _upsert(1)


def _cursor(conn, player, *, committed=False):
    query = 'SELECT value'
    if committed:
        query += ',(SELECT c.counts FROM practice_sync_cursor c WHERE c.player=p.player)'
    row = conn.execute(query + " FROM makina_progress p WHERE player=? AND kind='account' AND name='progress'",
                       (player,)).fetchone()
    try:
        state = progress_buckets.unpack(player, 'account', 'progress', row[0]) if row else None
        if committed and row and row[1] is not None:
            # An older, valid account row with newer chart buckets can
            # silently miss a distinct breakthrough. Compare counts from
            # the same *previous* commit, before advancing either cursor.
            cached = Counter(json.loads(row[1]))
            for key in ('makina_level', 'bond_level', 'companion'):
                del cached[key]
            if cached != Counter(state['counts']):
                return None
    except (ValueError, TypeError, KeyError):
        return None
    if not isinstance(state, dict) or _fresh().keys() - state.keys():
        return None
    if not all(k in state for k in ('first_event', 'first_reward', 'legacy')):
        return None
    if not isinstance(state['counts'], dict) or not isinstance(state['level_inputs'], dict):
        return None
    return state


def _mark(conn, player):
    # Imported snapshots can contain older explicit ids. Detect a backfill
    # below the cursor with an index seek, without counting the whole table.
    return dict(conn.execute("""SELECT
        (SELECT MIN(id) FROM practice_event WHERE player=?) AS first_event,
        (SELECT MAX(id) FROM practice_event WHERE player=?) AS last_event,
        (SELECT MIN(id) FROM reward WHERE player=?) AS first_reward,
        (SELECT MAX(id) FROM reward WHERE player=?) AS last_reward,
        (SELECT MAX(id) FROM evidence_event WHERE player=?) AS legacy""", (player,) * 5).fetchone())


def _matches(before, after):
    if before is None or before['legacy'] != after['legacy']:
        return False
    for name in ('event', 'reward'):
        if before['first_' + name] is not None and (
                before['first_' + name] != after['first_' + name] or
                before['last_' + name] > after['last_' + name]):
            return False
    return True


def _fresh():
    return dict(practice_through=0, evidence_through=0, counts={}, watch={}, last_event=None, last_reward=None,
                days=[], first_weeks={}, has_goal=False, familiar=None,
                # Just the two cumulative inputs to the level achievements.
                # They are never consulted for a player balance or a purchase.
                level_inputs=dict(exp=0, bond=0))


def _add(bucket, key, value):
    items = bucket.setdefault(key, [])
    if value in items:
        return False
    items.append(value)
    return True


def _chart_and_week(groups, counts, chart, behavior, week, stages):
    item = groups('chart', chart)
    family = FAMILY.get(behavior)
    if family and _add(item, 'kinds', behavior):
        counts[family] += 1
    for stage in stages:
        if stage in (1, 2, 3) and _add(item, 'crowns', stage):
            counts[CROWN[stage-1]] += 1
    if week is not None:
        known = groups('week', week)
        if _add(known, 'behaviors', behavior) and len(known['behaviors']) == 4:
            counts['variety_week'] += 1
    return item


def _seed_legacy(groups, counts, state, rules):
    specialist = set()
    for _, week, raw, proof, event in achievements.legacy_events(groups.conn, groups.player):
        spec = json.loads(raw)
        chart, category = spec.get('chart'), spec.get('category')
        behavior = spec.get('behavior_category', category)
        if (not chart or behavior == 'commission' or behavior not in rules['categories']
                or category not in (behavior, 'commission')):
            continue
        state['evidence_through'] = max(state['evidence_through'], event)
        counts['practice'] += 1
        counts['commission'] += category == 'commission'
        if behavior == 'specialist':
            specialist.add(proof)
        _chart_and_week(groups, counts, chart, behavior, week, ())
    counts['specialist'] = len(specialist)
    for chart, stage in groups.conn.execute("""SELECT c.chart,c.stage FROM crown_milestone c
        JOIN evidence_event e ON e.id=c.evidence_id AND e.player=c.player
        WHERE c.player=? AND e.achieved=1 AND e.grade IN ('A','B')""", (groups.player,)):
        _chart_and_week(groups, counts, chart, 'crown', None, (stage,))


def _slices(conn, player, start, end):
    while end is not None and (start is None or start < end):
        if start is not None and end - start <= BATCH:
            yield start, end
            break
        args = [player]
        query = 'SELECT id FROM practice_event WHERE player=?'
        if start is not None:
            query += ' AND id>?'
            args.append(start)
        row = conn.execute(query + ' ORDER BY id LIMIT 1 OFFSET ?', (*args, BATCH - 1)).fetchone()
        last = row[0] if row else end
        yield start, last
        start = last


def _prior_groups(conn, player, groups, through):
    """A recovered goal can join a play indexed during an earlier transaction."""
    seen, specialists, played = set(), set(), {}
    keys = sorted(groups)
    if through is not None:
        for start in range(0, len(keys), 200):
            batch = keys[start:start+200]
            # Compute revision status only for rows that matched a sought
            # pair. As a WHERE filter PG can run this subquery on thousands
            # of unrelated earlier rows before it performs the join.
            query = ('WITH sought(chart,publication) AS (VALUES ' + ','.join('(?,?)' for _ in batch) + ') '
                     'SELECT e.chart,e.publication,e.kind,e.spec,(' + practice_revision.current() + ') AS active '
                     'FROM sought s JOIN practice_event e ON e.chart=s.chart AND e.publication=s.publication '
                     "WHERE e.player=? AND e.id<=? AND e.kind<>'gold'")
            args = [part for pair in batch for part in pair]
            for chart, pub, kind, raw, active in conn.execute(query, (*args, player, through)):
                if not active:
                    continue
                spec = json.loads(raw)
                behavior = spec.get('behavior_category', spec['category'])
                key = chart, pub
                if kind == 'play':
                    seen.add(key)
                    played[key] = behavior
                if behavior == 'specialist':
                    specialists.add(key)
    return seen, specialists, played


def watch_goal(watch, fact):
    # A specialist session still has a real training direction after gold.
    # Other completed goals can retire once gold needs no further checks.
    key = str(fact['target'])
    if fact['training'] or not fact['gold']:
        watch[key] = fact['gold'] or watch.get(key, False)
    else:
        watch.pop(key, None)


def _lookup_keys(records, prefix):
    for row in records:
        key = row['chart'], row['publication']
        if row['behavior'] == 'specialist':
            # A specialist goal alone also counts. A play filter cannot exclude it.
            yield key
        elif row['kind'] == 'play' or row['behavior'] in ('discovery', 'replay'):
            if prefix is None or prefix.may_contain(key):
                yield key


def _events(groups, counts, state, start, end, prefix):
    records = list(continuous_history.records(groups.conn, groups.player, after=start, through=end,
                                              with_references=False))
    goals = list(goal_rewards.facts(groups.conn, groups.player, after=start, through=end))
    groups.load('chart', {r['chart'] for r in records + goals})
    groups.load('week', {r['week'] for r in records + goals if r['week'] is not None})
    groups.load('gold', {f['target'] for f in goals if f['gold']})
    keys = set(_lookup_keys(records, prefix))
    seen, specialist, played = _prior_groups(groups.conn, groups.player, keys, start)
    days = set(state['days'])
    for row in records:
        chart, behavior, event = row['chart'], row['behavior'], row['event_id']
        key = chart, row['publication']
        if row['kind'] != 'play' and behavior in ('discovery', 'replay') and played.get(key) == behavior:
            continue
        state['practice_through'] = max(state['practice_through'], event)
        if row['kind'] == 'play' and key not in seen:
            counts['practice'] += 1
            seen.add(key)
        if behavior == 'specialist' and key not in specialist:
            counts['specialist'] += 1
            specialist.add(key)
        item = _chart_and_week(groups, counts, chart, behavior, row['week'],
                               row['crown_stages'] if behavior == 'crown' else ())
        if row['commission_key'] and _add(item, 'commissions', row['commission_key']):
            counts['commission'] += 1
        if row['kind'] == 'play':
            if prefix is not None:
                prefix.add(key)
            item.setdefault('first', event)
            # A favorite may have a separate PB card on every visit. Count
            # the actual practice weeks, even when the weekly budget ran out.
            # Once any chart has four, this page cannot be earned again.
            if state['familiar'] is None and row['week'] is not None:
                _add(item, 'play_weeks', row['week'])
                if len(item['play_weeks']) == 4:
                    state['familiar'] = chart
            day = _play_day(row)
            if day is not None:
                days.add(day)
    # Only the first 100 provable Shanghai dates can affect the day pages.
    state['days'] = sorted(days)[:DAY_LIMIT]
    for fact in goals:
        state['has_goal'] |= fact['kind'] == 'goal'
        watch_goal(state['watch'], fact)
        if fact['gold']:
            reached = groups('gold', fact['target'])
            if not reached:
                counts['gold_pass'] += 1
                reached['event'] = fact['event']
        if fact['level'] == 'stretch' and _add(groups('chart', fact['chart']), 'stretch', fact['target']):
            counts['stretch_pass'] += 1
        if fact['week'] is not None:
            week = groups('week', fact['week'])
            if _add(week, 'levels', fact['level']) and len(week['levels']) == 3:
                counts['three_level_week'] += 1


def _play_day(row):
    def day(stamp):
        return (stamp + 28800) // 86400 if stamp is not None else None
    if row['occurred_at'] is not None:
        return day(row['occurred_at'])
    lower, upper = day(row['interval_start']), day(row['interval_end'])
    return lower if lower == upper else None


def _rewards(groups, counts, state, through):
    after = state['last_reward']
    if after == through:
        return
    query = """SELECT SUM(exp),SUM(bond),week,MAX(tier),
        MAX(CASE WHEN kind='WeeklyExtra' AND entitlement='continuous/weekly/three_levels' THEN 1 ELSE 0 END),
        MAX(CASE WHEN kind='WeeklyExtra' AND entitlement='continuous/weekly/three_golds' THEN 1 ELSE 0 END),
        MAX(CASE WHEN kind='WeeklyExtra' AND entitlement='continuous/weekly/two_weeks' THEN 1 ELSE 0 END)
        FROM reward WHERE player=? AND id<=?"""
    args = [groups.player, through]
    if after is not None:
        query += ' AND id>?'
        args.append(after)
    rows = groups.conn.execute(query + ' GROUP BY week', args).fetchall()
    groups.load('week', {row[2] for row in rows if row[3] in (4, 5)})
    first = state['first_weeks']
    for exp, bond, week, tier, levels, golds, two in rows:
        for key, reached in (('three_levels', levels), ('three_golds', golds), ('two_weeks', two), ('full_week', tier == 5)):
            if reached:
                first[key] = min(week, first.get(key, week))
        state['level_inputs']['exp'] += exp
        state['level_inputs']['bond'] += bond
        if tier in (4, 5) and not groups('week', week).get('high'):
            groups('week', week)['high'] = True
            counts['high_growth_week'] += 1


def _result(state, rules):
    counts = Counter(state['counts'])
    levels = level_progress(state['level_inputs'], rules)
    counts.update(makina_level=levels['level'], bond_level=levels['bond_level'])
    counts['companion'] = int(levels['level'] >= 10) + int(levels['bond_level'] >= 5)
    for name in (*FAMILY.values(), *CROWN, 'variety_week', 'high_growth_week', 'gold_pass',
                 'stretch_pass', 'three_level_week', 'specialist', 'practice', 'commission'):
        counts.setdefault(name, 0)
    proof = dict(evidence_through=state['evidence_through'], reward_through=state['last_reward'] or 0)
    if state['practice_through']:
        proof['practice_through'] = state['practice_through']
    return counts, encode(proof)


def _advance(conn, player, rules, mark, state=None):
    fresh = state is None
    groups = progress_buckets.Buckets(conn, player, state)
    state = _fresh() if fresh else state
    counts = Counter(state['counts'])
    if fresh:
        _seed_legacy(groups, counts, state, rules)
    prefix = None
    for start, end in _slices(conn, player, state['last_event'], mark['last_event']):
        # A bound account may already have rewards and a cursor but no
        # indexed plays. Only the event cursor determines prefix coverage.
        if start is None and end != mark['last_event']:
            prefix = progress_buckets.PlayPrefix()
        _events(groups, counts, state, start, end, prefix)
    _rewards(groups, counts, state, mark['last_reward'])
    state.update(mark, counts=counts)
    return state, groups


def update(conn, player, rules, *, rebuild=False):
    mark = _mark(conn, player)
    state = None if rebuild else _cursor(conn, player, committed=True)
    if not _matches(state, mark):
        state = None
    groups = None
    if state is not None and any(state[k] != v for k, v in mark.items()):
        try:
            state, groups = _advance(conn, player, rules, mark, state)
        except progress_buckets.Incomplete:
            state = None
    if state is None:
        conn.execute('DELETE FROM makina_progress WHERE player=?', (player,))
        state, groups = _advance(conn, player, rules, mark)
    if groups is not None:
        groups.save(_upsert)
        raw = progress_buckets.pack(player, 'account', 'progress', state)
        conn.execute(UPSERT, (player, 'account', 'progress', raw))
    first_delivery.refresh(conn, player)
    result = _result(state, bond_catalog.effective(conn, player, rules))
    if rebuild:
        from .memory_window import reference
        conn.execute(UPSERT, (player, 'account', 'album', reference(conn, player, rules, state)))
        # The normal synchronization writes these counts just after update.
        # An explicit repair must also fix the numbers used by cached pages,
        # without moving any delivery, publication, retry or timing cursor.
        conn.execute('UPDATE practice_sync_cursor SET counts=? WHERE player=?', (encode(result[0]), player))
    return result


def _canonical(value):
    # Order inside a distinct set is immaterial. In particular older mission
    # rows have no defined order across query plans.
    return {k: sorted(v) if isinstance(v, list) else v for k, v in value.items()}


def audit(conn, player, rules, *, deep=False):
    """Read-only parity check. Deep mode also rebuilds every distinct set in memory."""
    state = _cursor(conn, player)
    mark = _mark(conn, player)
    if not state or any(state[k] != value for k, value in mark.items()):
        return False
    expected = achievements.progress(conn, player, rules)
    try:
        if _result(state, bond_catalog.effective(conn, player, rules)) != expected:
            return False
    except (ValueError, TypeError, KeyError, OverflowError):
        return False
    if not deep:
        return True
    if first_delivery.read(conn, player) != first_delivery.reference(conn, player):
        return False
    cached = conn.execute('SELECT counts FROM practice_sync_cursor WHERE player=?', (player,)).fetchone()
    try:
        if cached and json.loads(cached[0]) != dict(expected[0]):
            return False
    except (ValueError, TypeError, RecursionError):
        return False
    rebuilt, groups = _advance(conn, player, rules, mark)
    if rebuilt != state:
        return False
    from .memory_window import reference
    album = conn.execute("SELECT value FROM makina_progress WHERE player=? AND kind='account' AND name='album'",
                         (player,)).fetchone()
    if not album or album[0] != reference(conn, player, rules, rebuilt, check=True):
        return False
    for kind, name, raw in conn.execute(
            "SELECT kind,name,value FROM makina_progress WHERE player=? AND kind<>'account'", (player,)):
        saved = groups.known.pop((kind, name), None)
        try:
            if not saved or _canonical(saved) != _canonical(progress_buckets.unpack(player, kind, name, raw)):
                return False
        except (ValueError, TypeError, AttributeError):
            return False
    return not any(groups.known.values())
