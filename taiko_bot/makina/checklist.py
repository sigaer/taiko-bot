"""The next-session list: an ordered set of pointers to charts and original goals.

No action here issues a goal, touches a baseline or credits a reward. Feedback is read
back from the practice ledger that settlement already wrote.

Entry numbers never move while the entry exists, so a repeated 「移出清单 2」 cannot reach
the next song. `position` packs both: position = place * 100 + number.
"""
import json

from taiko_bot import goal_levels
from . import candidates, evidence, goal_rewards, goal_suggestions, memories
from .continuous_targets import ACTIVE
from .display_catalog import load_catalog

LIMIT = 8
SLOTS = 100
WORDS = {'热身': 'warmup', '延续': 'continue', '挑战': 'challenge'}
ROLES = {'warmup': '热身', 'continue': '延续', 'challenge': '挑战', 'free': '自选'}


def ideas(conn, grant, now, catalog, exclude=()):
    """{role: Suggestion} on different charts. The only place that asks the goal package for candidates."""
    found = goal_suggestions.session(conn, grant, now, None, catalog=catalog, exclude=exclude)
    picked = {'warmup': found.warmup, 'continue': found.carry, 'challenge': found.challenge}
    return {role: item for role, item in picked.items() if item}


def entries(conn, player):
    return [dict(row, number=row['position'] % SLOTS) for row in conn.execute(
        "SELECT c.*,t.status,t.completed_at,t.spec,t.baseline FROM practice_checklist c "
        'LEFT JOIN practice_target t ON t.id=c.target_id AND t.player=c.player '
        'WHERE c.player=? ORDER BY c.position LIMIT ?', (player, SLOTS))]


class Found:
    """Facts that arrived after an entry was added: played after it, before it, or impossible to tell."""
    def __init__(self):
        self.proven, self.unsure, self.older = [], [], []


def _events(conn, player, rows, *, detail=False):
    if not rows:
        return {}
    found = {row['chart']: Found() for row in rows}
    added = {row['chart']: row['added_at'] for row in rows}
    # A goal needs its detail even here: with several plays in between, its clock is only the last one's.
    column = 'detail' if detail else "CASE WHEN kind='play' THEN NULL ELSE detail END AS detail"
    for event in conn.execute(
            f'SELECT id,kind,chart,target_id,occurred_at,interval_start,interval_end,observed_at,{column} '
            'FROM practice_event WHERE player=? AND chart IN (' + ','.join('?' for _ in added)
            + ') AND observed_at>? ORDER BY id', (player, *added, min(added.values()))):
        since, facts = added[event['chart']], found[event['chart']]
        if event['observed_at'] <= since:
            continue
        last = event['occurred_at'] if event['occurred_at'] is not None else event['interval_end']
        if last is not None and last < since:
            facts.older.append(event)
        elif _first_possible(event) >= since:
            facts.proven.append(event)
        else:
            facts.unsure.append(event)
    return found


def _first_possible(event):
    """The earliest this can have happened, or 0 without any lower bound."""
    if event['occurred_at'] is not None and (event['kind'] == 'play' or json.loads(event['detail']).get('delta') == 1):
        return event['occurred_at']
    return event['interval_start'] or 0


def _outcome(row, found):
    """'' when nothing new is recorded, 'unsure' when it may be older than the entry, 'played',
    or a finished entry: 'done', 'reached', 'gold', 'earlier' (the goal stands, but not provably since it was added)."""
    def kinds(events):
        return {event['kind'] for event in events if row['target_id'] and event['target_id'] == row['target_id']}
    new = kinds(found.proven)
    if 'gold' in new:
        return 'gold'
    if 'goal' in new:
        return 'reached'
    late = row['status'] == 'completed' and row['completed_at'] and row['completed_at'] > row['added_at']
    if late or 'gold' in kinds(found.unsure + found.older):
        return 'earlier'
    if found.proven:
        return 'played' if row['target_id'] and row['role'] != 'warmup' else 'done'
    return 'unsure' if found.unsure else ''


def _finished(outcome):
    return outcome not in ('', 'unsure', 'played')


def _gone(row, grant, catalog, statuses=None):
    """Why this entry cannot be practised now. Without statuses only the shelf and the goal row are read."""
    if row['chart'] not in grant.eligible or row['chart'] in grant.ambiguous_charts or row['chart'] not in catalog:
        return 'shelf'
    if row['target_id'] is None:
        return ''
    if row['status'] not in (*ACTIVE, 'completed'):
        return 'goal'
    if statuses is not None and candidates.invalid_reason(json.loads(row['spec']), grant, statuses):
        return 'goal'
    return ''


def _statuses(grant, rows):
    return candidates.action_statuses(grant, [json.loads(row['spec']).get('action') for row in rows if row['spec']])


def first_open(conn, grant, catalog):
    """For the home page: the first unfinished, still available entry, or None. Two bounded queries."""
    rows = entries(conn, grant.player_id)
    events = _events(conn, grant.player_id, rows)
    for row in rows:
        if not _finished(_outcome(row, events[row['chart']])) and not _gone(row, grant, catalog):
            return dict(number=row['number'], chart=row['chart'], role=row['role'], target=row['target_id'])
    return None


def status(conn, player):
    """(entries, unfinished, observed_at of the newest result) without opening any receipt."""
    rows = entries(conn, player)
    events = _events(conn, player, rows)
    unfinished = sum(not _finished(_outcome(row, events[row['chart']])) for row in rows)
    return len(rows), unfinished, max((event['observed_at'] for found in events.values() for event in found.proven), default=0)


# Actions. Each one converges when the same message is handled twice.

def _put(conn, player, now, chart, target, role, origin):
    """A result code. The chart is the identity: naming another goal on it re-points the same entry."""
    rows = entries(conn, player)
    same = next((row for row in rows if row['chart'] == chart), None)
    if same:
        if target is None or same['target_id'] == target:
            return f"already/{same['number']}"
        conn.execute('UPDATE practice_checklist SET target_id=?,role=?,origin=?,added_at=? WHERE player=? AND chart=?',
                     (target, role, origin, now, player, chart))
        return f"changed/{same['number']}"
    if len(rows) >= LIMIT:
        return 'full'
    used = {row['number'] for row in rows}
    number = max(used, default=0) + 1
    if number >= SLOTS:
        number = next(n for n in range(1, SLOTS) if n not in used)
    place = max((row['position'] // SLOTS for row in rows), default=0) + 1
    conn.execute('INSERT INTO practice_checklist(player,chart,position,target_id,role,origin,added_at) '
                 'VALUES(?,?,?,?,?,?,?) ON CONFLICT(player,chart) DO NOTHING',
                 (player, chart, place * SLOTS + number, target, role, origin, now))
    return f'added/{number}'


def _add_target(conn, grant, number, now, catalog):
    player = grant.player_id
    row = conn.execute('SELECT id,status,spec,baseline FROM practice_target WHERE id=? AND player=?',
                       (number, player)).fetchone()
    if not row or not row['baseline']:
        return 'missing'
    spec = json.loads(row['spec'])
    entry = dict(row, chart=spec['chart'], target_id=row['id'])
    if _gone(entry, grant, catalog, _statuses(grant, [entry])):
        return 'gone'
    if row['status'] == 'completed':
        facts = goal_rewards.display_facts(conn, player, targets={number})
        if not goal_rewards.counts(spec) or facts is None or any(fact['gold'] for fact in facts):
            return 'finished'
    role = 'challenge' if goal_rewards.level(spec) == goal_levels.LEVELS[-1] else 'continue'
    return _put(conn, player, now, spec['chart'], number, role, f'goal/{number}')


def _add_memory(conn, grant, number, now, catalog):
    row = conn.execute('SELECT chart FROM personal_memory WHERE player=? AND number=?',
                       (grant.player_id, number)).fetchone()
    if not row or not row['chart']:
        return 'missing'
    if _gone(dict(chart=row['chart'], target_id=None), grant, catalog):
        return 'gone'
    return _put(conn, grant.player_id, now, row['chart'], None, 'free', f'memory/{number}')


def _add_ideas(conn, grant, roles, now, catalog):
    """Fill only the parts that have no unfinished entry, so a retry adds nothing."""
    player = grant.player_id
    rows = entries(conn, player)
    events = _events(conn, player, rows)
    held = {row['role']: row['number'] for row in rows
            if not _finished(_outcome(row, events[row['chart']])) and not _gone(row, grant, catalog)}
    wanted = [role for role in roles if role not in held]
    if not wanted:
        return f'already/{held[roles[0]]}' if len(roles) == 1 else 'arranged'
    found = ideas(conn, grant, now, catalog, exclude={row['chart'] for row in rows})
    result = [_put(conn, player, now, found[role].chart, found[role].number, role, 'idea/' + role)
              for role in wanted if role in found]
    added = [code for code in result if code.startswith('added/')]
    if len(added) == 1:
        return added[0]
    return 'arranged' if added else 'full' if 'full' in result else 'none'


def _remember(conn, player):
    """Settlement notices a finished list while it exists. Putting it away first must not lose that page."""
    moment = memories.finished_list(conn, player)
    if moment:
        memories.remember(conn, player, 'checklist', moment)


def act(conn, grant, command, now):
    player, verb = grant.player_id, command.verb
    if verb == 'r2.list_add':
        catalog = load_catalog(grant._songs, grant.catalog_revision)
        if command.preference == '目标':
            return _add_target(conn, grant, command.number, now, catalog)
        if command.preference == '回忆':
            return _add_memory(conn, grant, command.number, now, catalog)
        roles = (WORDS[command.preference],) if command.preference in WORDS else ('warmup', 'continue', 'challenge')
        return _add_ideas(conn, grant, roles, now, catalog)
    rows = entries(conn, player)
    if verb in ('r2.list_clear', 'r2.list_keep', 'r2.list_remove'):
        _remember(conn, player)
    if verb == 'r2.list_clear':
        conn.execute('DELETE FROM practice_checklist WHERE player=?', (player,))
        return 'cleared'
    if verb == 'r2.list_keep':
        events = _events(conn, player, rows)
        kept = 0
        for row in rows:
            outcome = _outcome(row, events[row['chart']])
            if _finished(outcome):
                conn.execute('DELETE FROM practice_checklist WHERE player=? AND chart=?', (player, row['chart']))
            else:
                kept += 1
                if outcome == 'played':  # the next session starts counting from here
                    conn.execute('UPDATE practice_checklist SET added_at=? WHERE player=? AND chart=?',
                                 (now, player, row['chart']))
        return 'kept' if kept else 'cleared'
    row = next((row for row in rows if row['number'] == command.number), None)
    if not row:
        return 'absent'
    if verb == 'r2.list_remove':
        conn.execute('DELETE FROM practice_checklist WHERE player=? AND chart=?', (player, row['chart']))
        return 'removed'
    if verb == 'r2.list_top':
        # "To the front" names a final place. "One step up" would move again on a retry.
        if row is not rows[0]:
            for place, item in enumerate((row, *(other for other in rows if other is not row)), 1):
                conn.execute('UPDATE practice_checklist SET position=? WHERE player=? AND chart=?',
                             (place * SLOTS + item['number'], player, item['chart']))
        return f"first/{row['number']}"
    raise ValueError('未知清单操作')


# Reading

def _score(observation):
    value = (observation or {}).get('record', {}).get('high_score')
    return value if type(value) is int and value > 0 else None


def _gap(spec, observation, passed):
    """(line name, points left) only for goals that are measured in points."""
    action = spec.get('action') or {}
    module = (spec.get('predicate') or {}).get('module')
    score = evidence.goal_measurement(spec, observation, 'high_score') if observation else None
    line = goal_levels.gold_score(action) if passed else action.get('target') if module == 'pb' else None
    if type(line) is not int or type(score) is not int or score >= line:
        return None
    return ('金合格线' if passed else '普通目标'), line - score


def attach(conn, grant, now, *, ideas_when_empty=True):
    player, catalog = grant.player_id, load_catalog(grant._songs, grant.catalog_revision)
    rows = entries(conn, player)
    events = _events(conn, player, rows, detail=True)
    current = {}
    if rows:
        current = {row['chart']: json.loads(row['observation']) for row in conn.execute(
            'SELECT chart,observation FROM practice_observation WHERE player=? AND chart IN ('
            + ','.join('?' for _ in rows) + ')', (player, *(row['chart'] for row in rows)))}
    statuses = _statuses(grant, rows)
    result = []
    for row in rows:
        found = events[row['chart']]
        spec = json.loads(row['spec']) if row['spec'] else None
        outcome = _outcome(row, found)
        passed = outcome in ('reached', 'gold') or bool(row['status'] == 'completed')
        scores = None
        # Several plays seen at once can start before the entry: then no gain is claimed for it.
        first = found.proven[0] if found.proven else None
        if first and (first['interval_start'] or 0) < row['added_at'] and json.loads(first['detail']).get('delta') != 1:
            first = None
        if first:
            details = [json.loads(event['detail']) for event in (first, found.proven[-1])]
            scores = _score(details[0]['previous_observation']), _score(details[1]['current_observation'])
        observation = current.get(row['chart'])
        result.append(dict(
            number=row['number'], chart=row['chart'], role=row['role'], spec=spec, outcome=outcome,
            target=row['target_id'], added=row['added_at'], unsure=bool(found.unsure) and not found.older,
            passed=passed, scores=scores, best=_score(observation),
            gap=_gap(spec, observation, passed) if spec and outcome != 'gold' else None,
            gone=_gone(row, grant, catalog, statuses)))
    preview = ideas(conn, grant, now, catalog) if ideas_when_empty and not rows else {}
    return dict(rows=result, preview=preview)
