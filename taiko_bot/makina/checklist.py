"""The next-session list: an ordered set of pointers to charts and original goals.

No action here issues a goal, touches a baseline or credits a reward. Feedback is read
back from the practice ledger that settlement already wrote.

Entry numbers never move while the entry exists, so a repeated 「移出清单 2」 cannot reach
the next song. `position` packs both: position = place * 100 + number.
"""
import json
from time import time

from taiko_bot import goal_levels
from . import button_scope, candidates, checklist_evidence, evidence, goal_rewards, goal_suggestions
from . import memories, practice_choices, practice_progress
from .continuous_targets import ACTIVE
from .shared_experience_query import RECEIPT_JOIN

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
    rows = []
    for item in conn.execute(
        "SELECT c.*,t.status,t.completed_at,t.spec,t.baseline,t.started_at FROM practice_checklist c "
        'LEFT JOIN practice_target t ON t.id=c.target_id AND t.player=c.player '
        'WHERE c.player=? ORDER BY c.position LIMIT ?', (player, SLOTS)):
        origin, _, cursor = item['origin'].partition('@')
        rows.append(dict(item, number=item['position'] % SLOTS, origin=origin,
                         cursor=int(cursor) if cursor.isdecimal() else 0))
    return rows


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


def _role(choice, role):
    # An explicit choice is allowed to be ambitious, including a distant
    # gold upgrade. It cannot occupy a warm-up or continuation slot.
    return role if choice.routine else 'challenge'


def _self_choices(conn, grant, rows, now):
    ids = {row['chart']: int(row['origin'][5:].partition('@')[0])
           for row in rows if row['origin'].startswith('self/')}
    verified = practice_choices.verified(conn, grant, now, ids.values())
    return {chart: play if verified.get(play) == chart else None for chart, play in ids.items()}


def _review(conn, grant, now, catalog, rows, *, detail=False):
    """Use the same current validation for existing entries as for adding one.

    A completed entry is no longer selectable. Its own verified result
    still belongs on the list while the original action is available.
    """
    events = checklist_evidence.read(conn, grant, rows, now, detail=detail)
    outcomes = {row['chart']: events[row['chart']].outcome(row) for row in rows}
    finished, pending = [], []
    for row in rows:
        if row['target_id']:
            if outcomes[row['chart']] in ('reached', 'gold', 'earlier'):
                finished.append(json.loads(row['spec'])['action'])
            else:
                pending.append(row['target_id'])
    statuses = candidates.action_statuses(grant, finished) if finished else {}
    choices = goal_suggestions.by_id(conn, grant, now, pending, catalog) if pending else {}
    independent = _self_choices(conn, grant, rows, now)
    result = []
    for row in rows:
        chart, target = row['chart'], row['target_id']
        play = independent.get(chart)
        choice = choices.get(target)
        gone = _gone(row, grant, catalog, statuses if target and target not in pending else None)
        if not gone and target in pending and (not choice or choice.chart != chart):
            gone = 'goal'
        if not gone and chart in independent and not play:
            gone = 'proof'
        result.append(dict(row, outcome='' if gone else outcomes[chart], gone=gone, play=play,
                           role=_role(choice, row['role']) if choice else row['role'],
                           distant=bool(choice and choice.distant), daily=not choice or choice.daily, events=events[chart]))
    return result


def selections(conn, grant, now, charts):
    """Recheck only overlapping self pointers. Even stale entries occupy their slot."""
    rows = conn.execute('SELECT chart,target_id,origin FROM practice_checklist WHERE player=?',
                        (grant.player_id,)).fetchall()
    offered = set(charts)
    checked = _self_choices(conn, grant, (row for row in rows if row['chart'] in offered), now)
    return {row['chart']: row['target_id'] for row in rows}, {chart for chart, play in checked.items() if not play}


def first_open(conn, grant, catalog, now=None):
    """The first usable entry in the player's chosen order."""
    rows = entries(conn, grant.player_id)
    for row in _review(conn, grant, int(time()) if now is None else now, catalog, rows):
        if not row['gone'] and not _finished(row['outcome']) and row['daily']:
            return dict(number=row['number'], chart=row['chart'], role=row['role'], target=row['target_id'])
    return None


def status(conn, grant, now):
    """Only count entries for this binding in the home hint. No recommendation batches are opened."""
    rows = entries(conn, grant.player_id)
    independent = _self_choices(conn, grant, rows, now)
    owned = [row for row in rows if independent.get(row['chart'], True)
             and not _gone(row, grant, grant.eligible) and (not row['target_id'] or
             practice_progress._same_grant(practice_progress.read_baseline(row['baseline']) or {}, grant))]
    events = checklist_evidence.read(conn, grant, owned, now)
    unfinished = sum(not _finished(events[row['chart']].outcome(row)) for row in owned)
    newest = max((event.observed_at for found in events.values() for event in found.proven), default=0)
    return len(owned), unfinished, newest


# Actions. Each one converges when the same message is handled twice.

def _origin(conn, player, source):
    # A fact already booked before this click can never finish the entry. The id keeps the
    # first-play seek bounded. The existing request and play clocks are still required.
    cursor = conn.execute('SELECT MAX(id) FROM practice_event WHERE player=?', (player,)).fetchone()[0] or 0
    return f'{source}@{cursor}'


def _put(conn, grant, now, chart, target, role, origin):
    """A result code. The chart is the identity: naming another goal on it re-points the same entry."""
    player = grant.player_id
    rows = entries(conn, player)
    same = next((row for row in rows if row['chart'] == chart), None)
    if same:
        if target is None:
            # Never demote a recommendation on a temporary eligibility or binding change.
            if same['target_id'] and _review(conn, grant, now, grant.display_charts, [same])[0]['gone']:
                return f"reserved/{same['number']}"
            linked = _self_choices(conn, grant, [same], now)
            replace = chart in linked and not linked[chart]
        else:
            replace = same['target_id'] != target
        if not replace:
            return f"already/{same['number']}"
        conn.execute('UPDATE practice_checklist SET target_id=?,role=?,origin=?,added_at=? WHERE player=? AND chart=?',
                     (target, role, _origin(conn, player, origin), now, player, chart))
        code = 'changed' if target is not None else 'renewed'
        return f"{code}/{same['number']}"
    if len(rows) >= LIMIT:
        return 'full'
    used = {row['number'] for row in rows}
    number = max(used, default=0) + 1
    if number >= SLOTS:
        number = next(n for n in range(1, SLOTS) if n not in used)
    place = max((row['position'] // SLOTS for row in rows), default=0) + 1
    conn.execute('INSERT INTO practice_checklist(player,chart,position,target_id,role,origin,added_at) '
                 'VALUES(?,?,?,?,?,?,?) ON CONFLICT(player,chart) DO NOTHING',
                 (player, chart, place * SLOTS + number, target, role, _origin(conn, player, origin), now))
    return f'added/{number}'


def _add_target(conn, grant, number, now, catalog):
    player = grant.player_id
    row = conn.execute(f'SELECT t.*,{practice_progress.RECEIPT_FIELDS} FROM practice_target t '
                       + RECEIPT_JOIN + 'WHERE t.id=? AND t.player=?', (number, player)).fetchone()
    if not row or not row['baseline']:
        return 'missing'
    choice = goal_suggestions.by_id(conn, grant, now, (number,), catalog).get(number)
    if not choice:
        if (row['status'] == 'completed' and practice_progress.can_follow(
                row, json.loads(row['spec']), practice_progress.read_baseline(row['baseline']), grant, now)):
            facts = goal_rewards.display_facts(conn, player, targets={number})
            if any(fact['gold'] for fact in facts or ()):
                return 'finished'
        return 'gone'
    role = 'challenge' if choice.level == goal_levels.LEVELS[-1] else _role(choice, 'continue')
    return _put(conn, grant, now, choice.chart, number, role, f'goal/{number}')


def _add_memory(conn, grant, number, now, catalog):
    row = conn.execute('SELECT chart FROM personal_memory WHERE player=? AND number=?',
                       (grant.player_id, number)).fetchone()
    if not row or not row['chart']:
        return 'missing'
    if _gone(dict(chart=row['chart'], target_id=None), grant, catalog):
        return 'gone'
    return _put(conn, grant, now, row['chart'], None, 'free', f'memory/{number}')


def _add_ideas(conn, grant, roles, now, catalog):
    """Fill only the parts that have no unfinished entry, so a retry adds nothing."""
    player = grant.player_id
    rows = entries(conn, player)
    held = {row['role']: row['number'] for row in _review(conn, grant, now, catalog, rows)
            if not row['gone'] and not _finished(row['outcome'])}
    wanted = [role for role in roles if role not in held]
    if not wanted:
        return f'already/{held[roles[0]]}' if len(roles) == 1 else 'arranged'
    found = ideas(conn, grant, now, catalog, exclude={row['chart'] for row in rows})
    result = [_put(conn, grant, now, found[role].chart, found[role].number, role, 'idea/' + role)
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


def _selection(conn, player):
    """At most eight entries, measured inside the same write transaction as the edit."""
    return {chart: (position, target, origin, added) for chart, position, target, origin, added in conn.execute(
        'SELECT chart,position,target_id,origin,added_at FROM practice_checklist WHERE player=? ORDER BY position',
        (player,))}


def _subject(verb, before, after):
    if before == after:
        return 'list'
    if verb != 'r2.list_add':
        return 'edit'
    added = []
    for chart, row in after.items():
        if before.get(chart) == row:
            continue
        _, target, origin, _ = row
        if target:
            added.append(str(target))
        elif origin.startswith('self/'):
            added.append('p' + origin[5:].partition('@')[0])
    return 'add/' + '/'.join(added) if added else 'edit'


def act(conn, grant, command, now, *, receipt=None):
    # Different requests can share the same timestamp or change the list
    # before the read-only page snapshot. Only this edit belongs on its ACK.
    before = _selection(conn, grant.player_id) if receipt is not None else None
    outcome = _edit(conn, grant, command, now)
    if receipt is not None:
        receipt['list_subject'] = _subject(command.verb, before, _selection(conn, grant.player_id))
    return outcome


def _edit(conn, grant, command, now):
    player, verb = grant.player_id, command.verb
    if verb == 'r2.list_add':
        catalog = grant.display_charts
        if command.preference == '自主':
            chart = practice_choices.verified(conn, grant, now, (command.number,)).get(command.number)
            if not chart:
                return 'missing'
            if chart not in catalog:
                return 'gone'
            return _put(conn, grant, now, chart, None, 'free', f'self/{command.number}')
        if command.preference == '目标':
            return _add_target(conn, grant, command.number, now, catalog)
        if command.preference == '回忆':
            return _add_memory(conn, grant, command.number, now, catalog)
        roles = (WORDS[command.preference],) if command.preference in WORDS else ('warmup', 'continue', 'challenge')
        return _add_ideas(conn, grant, roles, now, catalog)
    rows = entries(conn, player)
    # Repeat the content check in the same serialized write as the edit.
    button_scope.check_list(command, rows)
    if verb in ('r2.list_clear', 'r2.list_keep', 'r2.list_remove'):
        _remember(conn, player)
    if verb == 'r2.list_clear':
        conn.execute('DELETE FROM practice_checklist WHERE player=?', (player,))
        return 'cleared'
    if verb == 'r2.list_keep':
        catalog = grant.display_charts
        kept = 0
        for row in _review(conn, grant, now, catalog, rows):
            outcome = row['outcome']
            if _finished(outcome):
                conn.execute('DELETE FROM practice_checklist WHERE player=? AND chart=?', (player, row['chart']))
            else:
                kept += 1
                if outcome == 'played':  # the next session starts counting from here
                    conn.execute('UPDATE practice_checklist SET added_at=?,origin=? WHERE player=? AND chart=?',
                                 (now, _origin(conn, player, row['origin']), player, row['chart']))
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
    player, catalog = grant.player_id, grant.display_charts
    rows = entries(conn, player)
    checked = _review(conn, grant, now, catalog, rows, detail=True)
    visible = [row['chart'] for row in checked if not row['gone']]
    current = evidence.capture_many(grant, visible) if visible else {}
    result = []
    for row in checked:
        found, outcome = row['events'], row['outcome']
        spec = json.loads(row['spec']) if row['spec'] and not row['gone'] else None
        passed = bool(spec and (outcome in ('reached', 'gold') or row['status'] == 'completed'))
        observation = current.get(row['chart'])
        if observation and not evidence._complete_counters(observation):
            observation = None
        result.append(dict(
            number=row['number'], chart=row['chart'], role=row['role'], spec=spec, outcome=outcome,
            target=row['target_id'], added=row['added_at'], unsure=bool(found.unsure) and not found.older,
            passed=passed, best=_score(observation), play=row['play'],
            gap=_gap(spec, observation, passed) if spec and outcome != 'gold' else None,
            gone=row['gone'], distant=row['distant'], **(found.progress() if not row['gone'] else {})))
    preview = ideas(conn, grant, now, catalog) if ideas_when_empty and not rows else {}
    return dict(rows=result, preview=preview, list_stamp=button_scope.list_stamp(rows))
