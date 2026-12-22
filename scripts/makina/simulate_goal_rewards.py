"""What one week pays under the goal table, by plays and by how many goals are reached."""
from math import ceil

from taiko_bot.goal_levels import LABELS, LEVELS
from taiko_bot.makina.collection_catalog import TITLES
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.goal_rewards import TABLES
from taiko_bot.makina.reward_policy import RewardPolicy

SCENARIOS = (  # name, plays, {level: (reached, gold)}, weeks in a row
    ('只玩 1 张，没有达成目标', 1, {}, False),
    ('玩 3 张，达成 1 个适当', 3, {'growth': (1, 0)}, True),
    ('玩 6 张，轻松、适当、挑战各 1 个', 6, {'daily': (1, 0), 'growth': (1, 0), 'stretch': (1, 0)}, True),
    ('玩 6 张，同上且全部金合格', 6, {'daily': (0, 1), 'growth': (0, 1), 'stretch': (0, 1)}, True),
    ('玩 12 张，达成 6 个轻松', 12, {'daily': (6, 0)}, True),
    ('玩 12 张，达成 6 个挑战', 12, {'stretch': (6, 0)}, True),
    ('玩 12 张，全部挑战金合格', 12, {'stretch': (0, 12)}, True),
)


def week(plays, goals, streak, table, tiers, policy):
    growth = policy.growth(plays)
    reached = [tier for tier in tiers if tier['growth'] <= growth]
    base = sum(t['exp'] for t in reached), sum(t['sand'] for t in reached)
    bonus = min(table['cap'], sum(table['levels'][name]['pass'] * done + table['levels'][name]['gold'] * gold
                                  for name, (done, gold) in goals.items()))
    earned = {'first_play': plays > 0, 'two_weeks': streak and plays > 0, 'three_levels': set(goals) == set(LEVELS),
              'three_golds': sum(gold for _, gold in goals.values()) >= 3}
    extra = sum(amount for name, _, _, amount in table['extras'] if earned[name])
    return base, bonus, extra


def main():
    table, tiers, policy = TABLES[-1][1], load_rules()['tiers'], RewardPolicy()
    print('档位：' + '；'.join(f"{LABELS[k]} 达成 {v['pass']} / 金合格 {v['gold']}" for k, v in table['levels'].items()))
    shop = sum(t.price for t in TITLES if t.price)
    print('| 场景 | 原 EXP / 星砂 | 新 EXP / 星砂 | 集齐商店（周） |\n| --- | --- | --- | --- |')
    for name, plays, goals, streak in SCENARIOS:
        (exp, sand), bonus, extra = week(plays, goals, streak, table, tiers, policy)
        total = sand + bonus + extra
        print(f'| {name} | {exp} / {sand} | {exp+bonus+extra} / {total} | {ceil(shop/total) if total else "—"} |')


if __name__ == '__main__':
    main()
