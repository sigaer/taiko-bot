"""Player-scoped, stable ordered read models for QQ pagination."""
from bisect import bisect_right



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
