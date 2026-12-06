"""Page-scoped practice and reward ledger reads."""
import json

from .practice_pages import read as practice_page
from .plan_state import settings
from .views import profile_view
from .weekly_budget import week_value


def _weekly_events(conn, player, week, page, size):
    where = 'WHERE e.player=? AND e.reward_week=?'
    args = (player, week)
    total = conn.execute('SELECT COUNT(*) FROM practice_event e '+where, args).fetchone()[0]
    rows = conn.execute("SELECT e.id,e.kind,e.target_id,e.spec,e.occurred_at,e.interval_start,e.interval_end,w.slot,w.growth,"
                        "w.event_id AS credited_event FROM practice_event e LEFT JOIN weekly_reward_opportunity w "
                        "ON (w.player,w.week,w.chart)=(e.player,e.reward_week,e.chart) "+where+
                        " ORDER BY e.id DESC LIMIT ? OFFSET ?", (*args, size, (page-1)*size))
    return [dict(row, practice_spec=json.loads(row['spec']), at=row['occurred_at'] or row['interval_end'])
            for row in rows], total


def _rewards(conn, player, week, page, size):
    args = (player, week)
    total = conn.execute('SELECT COUNT(*) FROM reward WHERE player=? AND week=?', args).fetchone()[0]
    rows = conn.execute('SELECT r.*,COALESCE(e.spec,m.spec) AS practice_spec FROM reward r '
                        'LEFT JOIN weekly_reward_opportunity w ON (w.player,w.week,w.reward_id)=(r.player,r.week,r.id) '
                        'LEFT JOIN practice_event e ON e.id=w.event_id LEFT JOIN mission m ON m.id=r.mission_id '
                        'WHERE r.player=? AND r.week=? ORDER BY r.id DESC LIMIT ? OFFSET ?',
                        (*args, size, (page-1)*size))
    items = [dict(row) for row in rows]
    paid = {row['id']: row for row in items if row['kind'] == 'PracticeReward'}
    if paid:
        marks = ','.join('?' for _ in paid)
        for reward, target, spec in conn.execute(
                'SELECT w.reward_id,g.target_id,g.spec FROM weekly_reward_opportunity w '
                'JOIN practice_event p ON p.id=w.event_id JOIN practice_event g ON '
                "(g.player,g.chart,g.publication)=(p.player,p.chart,p.publication) AND g.kind='goal' "
                f'WHERE w.player=? AND w.week=? AND w.reward_id IN ({marks}) ORDER BY g.target_id',
                (*args, *paid)):
            paid[reward].setdefault('goals', []).append((target, json.loads(spec)))
    return items, total


def read_model(conn, player, week, now, notice, rules, page, page_size, *, page_name=None, number=None,
               publication=None, grant=None):
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    policy, used, growth = week_value(conn, player, week)
    paid = conn.execute('SELECT COUNT(tier) FROM reward WHERE player=? AND week=?', (player, week)).fetchone()[0]
    cards, total = practice_page(conn, player, week, page_name, number, page, used >= policy.opportunities,
                                 publication, grant)
    result = dict(profile=profile_view(conn, player, rules), missions=cards, practice_total=total, notice=notice,
        cycle=dict(start=week, end=cycle['end_at'], grace_end=cycle['grace_end'], status='open',
                   original_cap=100, normalized_growth=growth, paid_tiers=paid, cycle_quality='full',
                   raw_earned=growth, adjusted_cap=100),
        preferences=settings(conn, player), weekly_replacement_count=0, history=[], history_total=0,
        rewards=[], rewards_total=0, continuous=True, opportunities_used=used, opportunities_limit=policy.opportunities)
    if page_name in (None, '奖励'):
        result['rewards'], result['rewards_total'] = _rewards(conn, player, week, page, page_size)
    if page_name == '本周练习记录':
        result['history'], result['history_total'] = _weekly_events(conn, player, week, page, page_size)
    if page_name in (None, '历史'):
        result['history_total'] = conn.execute('SELECT COUNT(*) FROM activity WHERE player=?', (player,)).fetchone()[0]
        for row in conn.execute('SELECT * FROM activity WHERE player=? ORDER BY id DESC LIMIT ? OFFSET ?',
                                (player, page_size, (page-1)*page_size)):
            spec = json.loads(row['reference'])['spec'] if row['kind'] == 'PracticeVerified' else None
            result['history'].append(dict(row, practice_spec=spec))
    return result
