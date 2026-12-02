"""Explicitly replan pending offers from current recommendations without resetting a profile."""
import json

from .ledger import activity, crown_state, encode
from .planning import missions, select


def refresh(conn, grant, week, now, pool):
    player = grant.player_id
    if not pool:
        return '当前没有可核验的推荐目标，请先查看「推荐歌曲」并在材料可用后重试。'
    rows = missions(conn, player, week)
    earned = conn.execute('SELECT 1 FROM reward WHERE player=? AND week=? LIMIT 1', (player, week)).fetchone()
    if earned or any(row['status'] == 'completed' for row in rows):
        return '本周已有完成记录或奖励，计划已冻结；下周会直接使用推荐目标。'
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    if now >= cycle['end_at']:
        return '本周已结束，未接受目标不再调整。'
    reserved = [row['spec'] for row in rows if row['status'] in ('accepted', 'abandoned')]
    selected = select(json.loads(cycle['rules']), pool, crown_state(conn, player), reserved=reserved)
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
        return '已同步当前推荐；已接受任务、独立基线和资产均已保留。'
    return '本周任务已与当前推荐一致。'
