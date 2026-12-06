"""Bounded target reads for the active sheet, pinned charts, history and goal details."""
import json

from . import candidates, receipt_goals
from .practice_progress import attach_facts, projection

PAGE_SIZE = 3
LISTS = ('任务', '委托', '选择练习', '长期关注', '历史练习')
DETAILS = ('详情', '接受', '替换', '放弃')


def _sheet(conn, player, grant):
    batch = getattr(grant, '_batch', None)
    receipt = batch.held_receipt(growth=False) if batch else None
    if not receipt:
        return None, -1, []
    sync = conn.execute('SELECT reason FROM practice_delivery_sync WHERE player=? AND delivery=?',
                        (player, receipt['id'])).fetchone()
    if sync and sync[0] != 'synchronized':
        return None, -1, []
    return receipt['batch'], receipt['id'] if sync else -1, json.loads(receipt['actions'])


def _current(conn, player, grant, week, page, full):
    batch, delivery, ids = _sheet(conn, player, grant)
    if not ids:
        return [], 0
    by_action = {}
    for row in conn.execute('SELECT t.*,e.action AS exposed FROM practice_target_exposure e '
                            'JOIN practice_target t ON t.id=e.target WHERE e.delivery=? AND t.player=? ORDER BY t.id',
                            (delivery, player)):
        by_action.setdefault(row['exposed'], []).append(dict(row, spec=json.loads(row['spec'])))
    missing_ids = {action for action in ids if not any(t['spec']['category'] not in ('replay','discovery')
                   for t in by_action.get(action, ()))}
    fallback = receipt_goals.missing(grant, batch, missing_ids, week, conn, full=full)
    charts = {}
    for position, action in enumerate(ids):
        targets = by_action.get(action, [])
        if action in fallback:
            spec, progress = fallback[action]
            targets = [dict(id=-1-position, spec=spec, status='offered', base_points=0, progress=progress,
                            baseline=None, started_at=None), *targets]
        for row in targets:
            charts.setdefault(row['spec']['chart'], {})[row['id']] = row
    start = (page-1)*PAGE_SIZE
    shown = []
    for group in list(charts.values())[start:start+PAGE_SIZE]:
        for row in group.values():
            row['goals'] = len(group)
            shown.append(row)
    return shown, len(charts)


def read(conn, player, week, name, number, page, full, publication, grant):
    if name not in (*LISTS, *DETAILS, '同谱目标', None):
        return [], 0
    args = dict(player=player, number=number, offset=(page-1)*PAGE_SIZE, size=PAGE_SIZE)
    targets, total = None, 0
    if name in ('任务', '选择练习', '委托'):
        targets, total = _current(conn, player, grant, week, page, full)
    elif name == '同谱目标':
        query = ("SELECT *,COUNT(*) OVER() AS total FROM practice_target WHERE player=:player "
                 "AND json_extract(spec,'$.chart')=(SELECT json_extract(spec,'$.chart') FROM practice_target "
                 "WHERE player=:player AND id=:number) ORDER BY id DESC LIMIT :size OFFSET :offset")
    elif name is None or name in DETAILS:
        query = 'SELECT * FROM practice_target WHERE player=:player'
        if name is not None:
            query += ' AND id=:number'
        query += ' ORDER BY id'
    else:
        _, delivery, actions = _sheet(conn, player, grant)
        args.update(delivery=delivery, actions=json.dumps(actions))
        held = ('WITH held AS (SELECT e.target,MIN(a.key) AS position FROM json_each(:actions) a '
                'JOIN practice_target_exposure e ON e.action=a.value AND e.delivery=:delivery '
                'JOIN practice_target t ON t.id=e.target AND t.player=:player GROUP BY e.target), ')
        section = 'WHERE t.player=:player'
        if name == '历史练习':
            section += " AND h.target IS NULL AND t.status!='accepted'"
        elif name == '长期关注':
            section += " AND h.target IS NULL AND t.status='accepted'"
        selected = (held + ' selected AS (SELECT t.id,json_extract(t.spec,\'$.chart\') AS chart,'
                    'COALESCE(h.position,-t.id) AS position FROM practice_target t '
                    'LEFT JOIN held h ON h.target=t.id ' + section + ') ')
        # Archive and pinned lists fetch only a bounded preview of each chart.
        query = (selected + ', grouped AS (SELECT chart,MIN(position) AS seq,COUNT(*) OVER() AS total '
                 'FROM selected GROUP BY chart ORDER BY seq,chart LIMIT :size OFFSET :offset), '
                 'ranked AS (SELECT s.*,ROW_NUMBER() OVER(PARTITION BY s.chart ORDER BY s.position,s.id) AS rank,'
                 'COUNT(*) OVER(PARTITION BY s.chart) AS goals FROM selected s JOIN grouped g ON g.chart=s.chart) '
                 'SELECT t.*,g.total,s.goals FROM grouped g JOIN ranked s ON s.chart=g.chart AND s.rank<=3 '
                 'JOIN practice_target t ON t.id=s.id ORDER BY g.seq,g.chart,s.position,t.id')
    if targets is None:
        targets = [dict(row, spec=json.loads(row['spec'])) for row in conn.execute(query, args)]
        total = targets[0].get('total', len(targets)) if targets else 0
    actual = [row for row in targets if row['id'] > 0]
    attach_facts(conn, player, week, actual)
    statuses = None
    if grant and name is not None and actual:
        statuses = candidates.action_statuses(grant, [row['spec'].get('action') for row in actual])
    for row in actual:
        validity = candidates.invalid_reason(row['spec'], grant, statuses) if statuses is not None else None
        row.update(accepted_at=row['started_at'], base_points=0, reward_opportunity=True,
                   progress=projection(row, full=full, publication=publication, validity=validity, grant=grant))
        if isinstance(row['observation'], dict):
            row['observation'] = json.dumps(row['observation'])
        if isinstance(row['baseline'], dict):
            row['baseline'] = json.dumps(row['baseline'])
        row.pop('facts')
    return targets, total
