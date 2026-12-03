"""Player-scoped, stable ordered read models for QQ pagination."""
from bisect import bisect_right
import json

from .plan_state import settings, exchanges
from .planning import missions, nominal, value_cycle


def profile_view(conn, player, rules):
    result = dict(conn.execute('SELECT exp,sand,bond FROM profile WHERE player=?', (player,)).fetchone())
    result.update(level_progress(result, rules))
    return result


def level_progress(totals, rules):
    result = {}
    boundaries = [0]
    for level in range(1, rules['level_cap']):
        boundaries.append(boundaries[-1] + rules['exp_base'] + (level - 1) * rules['exp_step'])
    for name, value, steps in [('level', totals['exp'], boundaries),
                               ('bond', totals['bond'], rules['bond_thresholds'])]:
        level = bisect_right(steps, value)
        result['level' if name == 'level' else 'bond_level'] = level
        result[name + '_progress'] = value - steps[level - 1]
        result[name + '_needed'] = steps[level] - steps[level - 1] if level < len(steps) else None
    return result


def read_model(conn, player, week, now, notice, page, page_size):
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    rows = missions(conn, player, week)
    value = value_cycle(cycle, rows)
    # Paid tiers are from the ledger, even when a pending systemic change has
    # made a new threshold reachable but no settlement has occurred yet.
    value['paid_tiers'] = conn.execute('SELECT COUNT(tier) FROM reward WHERE player=? AND week=?',
                                      (player, week)).fetchone()[0]
    status = 'closed' if now >= cycle['grace_end'] else 'grace' if now >= cycle['end_at'] else 'open'
    value.update(start=week, end=cycle['end_at'], grace_end=cycle['grace_end'], status=status,
                 original_cap=cycle['original_cap'])
    mission_fields = ('id', 'status', 'spec', 'accepted_at', 'completed_at', 'reason', 'grade')
    rules = json.loads(cycle['rules'])
    cards = []
    for row in rows:
        card = {k: row[k] for k in mission_fields}
        card['base_points'] = nominal(rules, row['spec'])
        cards.append(card)
    result = dict(profile=profile_view(conn, player, rules), cycle=value, missions=cards, notice=notice)
    result['preferences'] = settings(conn, player)
    result['weekly_replacement_count'] = len(exchanges(conn, player, week))
    for name, table in [('history', 'activity'), ('rewards', 'reward')]:
        # Oldest first: page boundaries stay stable as new entries are appended.
        where = 'WHERE player=? AND week=?' if name == 'rewards' else 'WHERE player=?'
        args = (player, week) if name == 'rewards' else (player,)
        total = conn.execute(f'SELECT COUNT(*) FROM {table} {where}', args).fetchone()[0]
        offset = min(max(0, page - 1) * page_size, total)
        result[name + '_total'] = total
        clause = 'WHERE a.player=? AND a.week=?' if name == 'rewards' else 'WHERE a.player=?'
        result[name] = [dict(row) for row in conn.execute(
            f'SELECT a.*,m.spec AS practice_spec FROM {table} a LEFT JOIN mission m '
            f'ON m.player=a.player AND m.id=a.mission_id {clause} ORDER BY a.id LIMIT ? OFFSET ?',
            (*args, page_size, offset))]
    return result
