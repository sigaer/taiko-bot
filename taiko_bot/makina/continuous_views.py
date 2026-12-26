"""Page-scoped practice and reward ledger reads."""
import json
import re

from . import goal_rewards, weekly_tiers
from .practice_pages import read as practice_page
from .plan_state import settings
from .views import profile_view


def _weekly_events(conn, player, week, page, size):
    from .practice_revision import current
    where = 'WHERE e.player=? AND e.reward_week=? AND ' + current()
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
    extras = {name: title for name, title, *_ in (goal_rewards.table(week) or {'extras': ()})['extras']}
    for row in items:
        if row['kind'] in goal_rewards.KINDS:
            reference = json.loads(row['reference'])
            if row['kind'] == 'WeeklyExtra':
                row['extra'] = extras.get(reference['extra'], '')
                continue
            fact = conn.execute('SELECT spec FROM practice_event WHERE id=? AND player=?',
                                (reference['event'], player)).fetchone()
            row.update(level=reference['level'], grade=reference['grade'], practice_spec=fact[0] if fact else None)
    return items, total


# The amounts ledger.credit appends to its own summary. Nothing else of that text is read.
_CREDITED = re.compile(r'，(?:T(\d) )?EXP \+(\d+)、星砂 \+(\d+)、羁绊 \+(\d+)$')


def _activity(row):
    """What one activity row already says about itself, without another query."""
    kind, facts = row['kind'], dict(practice_spec=None)
    if kind in ('AchievementUnlocked', 'LegacyAchievement'):
        return dict(facts, achievement=row['reference'].partition('/')[2])
    found = _CREDITED.search(row['reason'])
    if found:
        tier, exp, sand, bond = found.groups()
        facts.update(tier=tier and int(tier), exp=int(exp), sand=int(sand), bond=int(bond))
    if kind not in ('PracticeVerified', *goal_rewards.KINDS):
        return facts
    reference = json.loads(row['reference'])
    if kind == 'PracticeVerified':
        facts['practice_spec'] = reference['spec']
    elif kind == 'WeeklyExtra':
        facts['extra'] = next((title for name, title, *_ in (goal_rewards.table(row['week']) or {'extras': ()})['extras']
                               if name == reference['extra']), '')
    else:
        facts.update(practice_spec=dict(chart=reference['chart']), level=reference['level'], grade=reference['grade'])
    return facts


def read_model(conn, player, week, now, notice, rules, page, page_size, *, page_name=None,
               publication=None, grant=None):
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    value = weekly_tiers.read(conn, player, week)
    policy, used, growth = value.policy, value.used, value.growth
    paid = conn.execute('SELECT COUNT(tier) FROM reward WHERE player=? AND week=?', (player, week)).fetchone()[0]
    cards, total = practice_page(conn, player, week, page_name, page, used >= policy.opportunities,
                                 publication, grant, now=now)
    result = dict(profile=profile_view(conn, player, rules), missions=cards, practice_total=total, notice=notice,
        cycle=dict(start=week, end=cycle['end_at'], grace_end=cycle['grace_end'], status='open',
                   original_cap=100, normalized_growth=growth, paid_tiers=paid, cycle_quality='full',
                   raw_earned=value.credited_growth, adjusted_cap=100),
        preferences=settings(conn, player), weekly_replacement_count=0, history=[], history_total=0,
        rewards=[], rewards_total=0, continuous=True, opportunities_used=used, opportunities_limit=policy.opportunities,
        goal_bonus=goal_rewards.summary(conn, player, week))
    if value.revised:
        result['verified_charts'] = value.verified
    if result['goal_bonus'] and page_name in ('主页', '适用目标', '聊聊', '周计划', '状态', '结算'):
        result['goal_bonus']['progress'] = goal_rewards.display_progress(conn, player, week)
    if page_name in (None, '奖励'):
        result['rewards'], result['rewards_total'] = _rewards(conn, player, week, page, page_size)
    if page_name == '本周练习记录':
        result['history'], result['history_total'] = _weekly_events(conn, player, week, page, page_size)
    if page_name in (None, '历史'):
        result['history_total'] = conn.execute('SELECT COUNT(*) FROM activity WHERE player=?', (player,)).fetchone()[0]
        for row in conn.execute('SELECT * FROM activity WHERE player=? ORDER BY id DESC LIMIT ? OFFSET ?',
                                (player, page_size, (page-1)*page_size)):
            result['history'].append(dict(row, **_activity(row)))
    return result
