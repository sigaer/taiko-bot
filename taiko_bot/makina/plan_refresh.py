"""Keep pending offers aligned with recommendations without resetting a profile."""
import json

from .ledger import activity, crown_state, encode
from .economy import evaluate_week
from .planning import missions, select, task, value_cycle


def refresh(conn, grant, week, now, pool):
    player = grant.player_id
    if not pool:
        return
    rows = missions(conn, player, week)
    earned = conn.execute('SELECT 1 FROM reward WHERE player=? AND week=? LIMIT 1', (player, week)).fetchone()
    if earned or any(row['status'] == 'completed' for row in rows):
        return
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    if now >= cycle['end_at']:
        return
    reserved = [row['spec'] for row in rows if row['status'] in ('accepted', 'abandoned')]
    rules = json.loads(cycle['rules'])
    selected = select(rules, pool, crown_state(conn, player), reserved=reserved)
    prior = value_cycle(cycle, rows)
    proposed = evaluate_week(rules, [task(spec) for spec in selected], [], json.loads(cycle['starting_crowns']))
    if len(proposed['issued_behavior_categories']) < len(prior['issued_behavior_categories']):
        # System removals still use settlement's audited invalidation path;
        # an automatic display change cannot downgrade the frozen quality gate.
        return
    desired = {encode(spec): spec for spec in selected if spec not in reserved}
    changed = 0
    for row in rows:
        if row['status'] != 'offered':
            continue
        key = encode(row['spec'])
        if key in desired:
            desired.pop(key)
        else:
            conn.execute("UPDATE mission SET status='replaced',reason='未接受目标已按当前推荐重新编排' WHERE id=?", (row['id'],))
            changed += 1
    for spec in desired.values():
        conn.execute("INSERT INTO mission(player,week,spec,status) VALUES(?,?,?,'offered')", (player, week, encode(spec)))
        changed += 1
    if changed:
        activity(conn, player, week, 'RecommendationPlanRefreshed', now,
                 '未接受目标已同步当前推荐，已接受基线与资产保留', grant.publication_id)
