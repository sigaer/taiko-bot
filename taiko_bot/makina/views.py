"""Player-scoped, stable ordered read models for QQ pagination."""
from bisect import bisect_right

from . import bond_catalog


def profile_view(conn, player, rules):
    """Balances, both levels, and the few relationship facts every page may use, in one read."""
    row = conn.execute("""SELECT p.exp,p.sand,p.bond,
        (SELECT c.rules FROM cycle c WHERE c.player=p.player ORDER BY c.week DESC LIMIT 1) AS frozen,
        (SELECT s.value FROM makina_setting s WHERE s.player=p.player AND s.name='nickname') AS nickname,
        (SELECT a.value FROM makina_setting a WHERE a.player=p.player AND a.name='bond.adjusted') AS adjusted,
        (SELECT h.value FROM makina_setting h WHERE h.player=p.player AND h.name='habits') AS habits
        FROM profile p WHERE p.player=?""", (player,)).fetchone()
    result = {key: row[key] for key in ('exp', 'sand', 'bond')}
    result.update(level_progress(result, bond_catalog.current(row['frozen'], rules)))
    # adjusted is a stage reached only because the thresholds came down, not by new practice.
    result.update(bond_name=bond_catalog.STAGE[result['bond_level']].name, nickname=row['nickname'] or '',
                  bond_adjusted=int(row['adjusted'] or 0), habits=row['habits'] != 'off')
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
