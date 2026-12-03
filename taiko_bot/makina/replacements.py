"""Single-slot exchanges under the growth ledger's write transaction."""
import json

from .adaptive import CONFIG, behavior, fits, goal_key, level
from .ledger import activity, crown_state, encode
from .notices import Notice
from .plan_state import exchanges
from .planning import missions, nominal, value_cycle
from .reason_codes import NoticeCode


def alternate(cycle, rows, lost, pool, crowns, *, manual=False):
    spec = lost['spec']
    rules = json.loads(cycle['rules'])
    used = [r['spec'] for r in rows if r['id'] != lost['id'] and r['status'] not in ('replaced', 'invalid')]
    previous = {goal_key(r['spec']) for r in rows}
    challenges = {goal_key(r['spec']) for r in rows if level(r['spec']) == 'stretch'}
    original = nominal(rules, spec)
    cap = value_cycle(cycle, rows)['raw_cap']
    choices = []
    for s in pool:
        if (s['category'] != spec['category'] or behavior(s) != behavior(spec)
                or goal_key(s) in previous or not fits(rules, s, used, crowns)
                or (manual and s['chart'] == spec['chart'])
                or (level(s) == 'stretch' and len(challenges) >= CONFIG['challenge_limit'])):
            continue
        points = nominal(rules, s)
        if points > original or (not manual and points != original):
            continue
        proposed = [dict(r, spec=s) if r['id'] == lost['id'] else r for r in rows]
        # A voluntary exchange must never convert prior effort into a new tier.
        if value_cycle(cycle, proposed)['raw_cap'] != cap:
            continue
        choices.append(s)
    return min(choices, key=lambda s: (level(spec) != level(s), original - nominal(rules, s)), default=None)


def issue(conn, player, week, lost, spec, reason):
    conn.execute("UPDATE mission SET status='replaced',reason=? WHERE id=?", (reason, lost['id']))
    lost['status'] = 'replaced'
    mid = conn.execute("INSERT INTO mission(player,week,spec,status,replaces) VALUES(?,?,?,'offered',?)",
                       (player, week, encode(spec), lost['id'])).lastrowid
    return dict(id=mid, spec=spec, status='offered', replaces=lost['id'])


def exchange(conn, player, week, mid, now, pool):
    ledger = exchanges(conn, player, week)
    if len(ledger) >= CONFIG['replacements']:
        return Notice(NoticeCode.EXCHANGE_LIMIT)
    rows = missions(conn, player, week)
    old = next((r for r in rows if r['id'] == mid), None)
    if not old:
        return Notice(NoticeCode.PRACTICE_NOT_FOUND)
    if old['status'] == 'accepted':
        return Notice(NoticeCode.EXCHANGE_ACCEPTED)
    if old['status'] not in ('offered', 'abandoned') or any(mid in tuple(pair) for pair in ledger):
        return Notice(NoticeCode.ALREADY_HANDLED)
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    chosen = alternate(cycle, rows, old, pool, crown_state(conn, player), manual=True)
    if not chosen:
        return Notice(NoticeCode.EXCHANGE_EMPTY)
    new = issue(conn, player, week, old, chosen, '玩家调整练习')
    conn.execute('INSERT INTO mission_replacement_history VALUES(?,?,?,?,?)', (mid, new['id'], player, week, now))
    activity(conn, player, week, 'PlayerExchange', now, '玩家调整练习', str(mid), new['id'])
    return Notice(NoticeCode.EXCHANGED, replacement_number=new['id'])
