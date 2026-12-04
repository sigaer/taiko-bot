"""The existing display contract over continuous goals and fixed weekly budgets."""
import json

from .continuous_targets import rows
from .plan_state import settings
from .views import profile_view
from .weekly_budget import week_value


def read_model(conn, player, week, now, notice, rules, page, page_size):
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    policy, used, growth = week_value(conn, player, week)
    paid = conn.execute('SELECT COUNT(tier) FROM reward WHERE player=? AND week=?', (player, week)).fetchone()[0]
    cards = []
    for row in rows(conn, player):
        observation = conn.execute('SELECT observation FROM practice_observation WHERE player=? AND chart=?',
                                   (player, row['spec']['chart'])).fetchone()
        cards.append(dict(row, accepted_at=row['started_at'], observation=observation[0] if observation else None,
                          base_points=0, reward_opportunity=True))
    result = dict(profile=profile_view(conn, player, rules), missions=cards, notice=notice,
        cycle=dict(start=week, end=cycle['end_at'], grace_end=cycle['grace_end'], status='open',
                   original_cap=100, normalized_growth=growth, paid_tiers=paid, cycle_quality='full',
                   raw_earned=growth, adjusted_cap=100),
        preferences=settings(conn, player), weekly_replacement_count=0,
        continuous=True, opportunities_used=used, opportunities_limit=policy.opportunities)
    for name, table in [('history', 'activity'), ('rewards', 'reward')]:
        where = 'WHERE player=? AND week=?' if name == 'rewards' else 'WHERE player=?'
        args = (player, week) if name == 'rewards' else (player,)
        total = conn.execute(f'SELECT COUNT(*) FROM {table} {where}', args).fetchone()[0]
        result[name+'_total'] = total
        result[name] = []
        for row in conn.execute(f'SELECT * FROM {table} {where} ORDER BY id DESC LIMIT ? OFFSET ?',
                                (*args, page_size, (page-1)*page_size)):
            item = dict(row, practice_spec=None)
            if name == 'history' and item['kind'] == 'PracticeVerified':
                item['practice_spec'] = json.loads(item['reference'])['spec']
            result[name].append(item)
    return result
