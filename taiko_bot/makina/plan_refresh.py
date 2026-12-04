"""Reconcile current display contracts with immutable weekly slots and the player's settings."""
from hashlib import sha256
import json

from .adaptive import CONFIG, compose, goal_key, level
from .ledger import activity, crown_state, encode
from .plan_state import exchanges, history, settings
from .planning import missions, value_cycle
from .replacements import alternate, issue


def _replace_missing(conn, grant, cycle, now, rows, allowed, crowns, pinned):
    player, week = grant.player_id, cycle['week']
    by_goal = {goal_key(s) for s in allowed}
    occupied = sum(r['status'] in ('accepted', 'completed', 'abandoned')
                   or (r['status'] == 'offered' and goal_key(r['spec']) in by_goal) for r in rows)
    # Reconcile a lost system slot before freely arranging the other offers.
    for row in rows.copy():
        if row['status'] != 'offered' or goal_key(row['spec']) in by_goal:
            continue
        other = alternate(cycle, rows, row, allowed, crowns) if occupied < CONFIG['weekly_slots'] else None
        if other:
            new = issue(conn, player, week, row, other, '未接受目标已按当前推荐重新编排')
            occupied += 1
            pinned.add(new['id'])
            rows.append(new)
            activity(conn, player, week, 'MissionReplaced', now, '推荐已更新', grant.publication_id, row['id'])
        else:
            conn.execute("UPDATE mission SET status='invalid',reason='原推荐动作已撤销' WHERE id=?", (row['id'],))
            row['status'] = 'invalid'
            activity(conn, player, week, 'CycleBudgetAdjusted', now, '当前没有相近目标', grant.publication_id, row['id'])


def _apply_offers(conn, cycle, rows, reserved, selected, allowed, crowns, first):
    player, week = cycle['player'], cycle['week']
    desired = selected[len(reserved):]
    open_rows = [r for r in rows if r['status'] == 'offered' and r not in reserved]
    for row in open_rows.copy():
        if row['spec'] in desired:
            desired.remove(row['spec'])
            open_rows.remove(row)
    # The week's first plan is laid out in full around what was continued from
    # last week, paid or not. Only later does a payout fix the slots.
    earned = not first and any(r['status'] == 'completed' for r in rows)
    if earned:
        challenges = {goal_key(r['spec']) for r in rows if level(r['spec']) == 'stretch'}
        renewable = [s for s in allowed if level(s) != 'stretch' or goal_key(s) in challenges
                     or len(challenges) < CONFIG['challenge_limit']]
        # After a payout rearrange within existing equivalent slots. A changed
        # receipt for the same still-valid goal must also get its own version.
        for row in open_rows:
            other = next((s for s in desired if goal_key(s) == goal_key(row['spec'])), None)
            if other is None:
                other = alternate(cycle, rows, row, desired, crowns)
            if other:
                rows.append(issue(conn, player, week, row, other, '未接受目标已按当前推荐重新编排'))
                desired.remove(other)
            elif row['spec'] not in allowed:
                renewed = next((s for s in renewable if goal_key(s) == goal_key(row['spec'])
                                and level(s) == level(row['spec'])), None)
                if renewed:
                    rows.append(issue(conn, player, week, row, renewed, '未接受目标已按当前推荐重新编排'))
                else:
                    conn.execute("UPDATE mission SET status='invalid',reason='未接受目标已按当前推荐重新编排' "
                                 "WHERE id=?", (row['id'],))
                    row['status'] = 'invalid'
    else:
        for row in open_rows:
            conn.execute("UPDATE mission SET status='replaced',reason='未接受目标已按当前推荐重新编排' WHERE id=?",
                         (row['id'],))
        conn.executemany("INSERT INTO mission(player,week,spec,status) VALUES(?,?,?,'offered')",
                         [(player, week, encode(spec)) for spec in desired])


def refresh(conn, grant, week, now, pool):
    player = grant.player_id
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    if now >= cycle['end_at']:
        return
    rows = missions(conn, player, week)
    last = conn.execute('SELECT input_digest FROM plan_generation WHERE player=? AND week=? ORDER BY id DESC LIMIT 1',
                        (player, week)).fetchone()
    first = last is None
    if not pool and (rows or not first):
        # No sheet has been issued for this score version yet. That revokes
        # nothing: keep the plan, or what was continued from last week, whose
        # goals settlement still checks one by one.
        return
    focus, intensity = settings(conn, player)
    crowns = crown_state(conn, player)
    adaptive = history(conn, player, week)
    effective = '挑战' if adaptive['boost'] and intensity == '均衡' else intensity
    inputs = dict(version=CONFIG['version'], focus=focus, intensity=intensity, effective=effective,
                  pool=pool, crowns=crowns, adaptive=adaptive)
    digest = sha256(encode(inputs).encode()).hexdigest()
    if last and last[0] == digest:
        return
    manual = exchanges(conn, player, week)
    rejected_ids = {r[0] for r in manual}
    pinned = {r[1] for r in manual}
    rejected = {goal_key(r['spec']) for r in rows if r['id'] in rejected_ids}
    allowed = [s for s in pool if goal_key(s) not in rejected]
    if not first:
        _replace_missing(conn, grant, cycle, now, rows, allowed, crowns, pinned)
    reserved = [r for r in rows if r['status'] in ('accepted', 'completed', 'abandoned') or
                (r['status'] == 'offered' and r['id'] in pinned and r['spec'] in allowed)]
    challenges = {goal_key(r['spec']) for r in rows if level(r['spec']) == 'stretch'}
    # A goal the player is in the middle of stays ahead of a fresh one.
    underway = {goal_key(r['spec']) for r in rows if r['status'] == 'offered' and r.get('baseline') is not None}
    selected, quotas = compose(json.loads(cycle['rules']), allowed, crowns, [r['spec'] for r in reserved],
                               focus, effective, adaptive['recent'], challenges, underway)
    _apply_offers(conn, cycle, rows, reserved, selected, allowed, crowns, first)
    actual = missions(conn, player, week)
    ids = [r['id'] for r in actual if r['status'] not in ('invalid', 'replaced')]
    snapshot = dict(inputs, quotas=quotas, reserved=[r['id'] for r in reserved], selected=ids,
                    prior_challenges=sorted(challenges, key=encode), rejected=sorted(rejected_ids))
    snapshot.pop('adaptive')
    conn.execute('INSERT INTO plan_generation(player,week,at,version,input_digest,snapshot,adaptive_profile_snapshot) '
                 'VALUES(?,?,?,?,?,?,?)', (player, week, now, CONFIG['version'], digest, encode(snapshot), encode(adaptive)))
    if first:
        conn.execute('UPDATE cycle SET original_cap=? WHERE player=? AND week=?',
                     (value_cycle(cycle, actual)['raw_cap'], player, week))
    else:
        activity(conn, player, week, 'RecommendationPlanRefreshed', now, '本周计划已更新', grant.publication_id)
