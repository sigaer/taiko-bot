"""Deterministic review scenarios; do not estimate real player population behavior."""
import json
from math import ceil
from pathlib import Path

from taiko_bot.makina.reward_policy import RewardPolicy
from taiko_bot.makina.collection_catalog import TITLES
from taiko_bot.makina.economy import Task, evaluate_week, load_rules


def project(count, rules, policy):
    growth = policy.growth(count)
    tiers = [tier for tier in rules['tiers'] if tier['growth'] <= growth]
    return dict(opportunities=min(count, policy.opportunities), growth=growth,
                exp=sum(t['exp'] for t in tiers), sand=sum(t['sand'] for t in tiers), tiers=len(tiers))


def reports():
    rules, policy = load_rules(), RewardPolicy()
    shop = [dict(id=t.id, name=t.name, price=t.price) for t in TITLES if t.price is not None]
    rows = [project(n, rules, policy) | dict(plays=n) for n in range(15)]
    replay = [Task('replay', str(i), 'play') for i in range(12)]
    pb = [Task('score_growth', str(i), 'pb') for i in range(12)]
    mixed = ([Task('replay', str(i), 'play') for i in range(5)]
             + [Task('discovery', str(i), 'first') for i in range(5, 8)]
             + [Task('score_growth', '8', 'pb'), Task('specialist', '9', 'progress'),
                Task('crown', '10', 'milestone', 1, 2),
                Task('commission', '8', 'growth', behavior_category='score_growth')])
    scenarios = []
    for name, tasks in [('普通玩家：12 张回访', replay), ('高阶玩家：12 张个人最佳目标', pb),
                        ('旧满额混合计划：12 项、11 张谱面', mixed)]:
        old = evaluate_week(rules, tasks, tasks, {})
        charts = len({t.chart for t in tasks})
        scenarios.append(dict(name=name, charts=charts,
            old={key: old[key] for key in ('raw_cap', 'raw_earned', 'normalized_growth', 'cycle_quality', 'exp', 'sand')},
            approved=project(charts, rules, policy)))
    total = sum(t['price'] for t in shop)
    purchasing = [dict(id=t['id'], weeks_at_6=ceil(t['price']/20), weeks_at_12=ceil(t['price']/80)) for t in shop]
    output = dict(policy=policy.snapshot(), old_rule=rules['version'], mapping=rows, scenarios=scenarios,
                  buying_power=purchasing, whole_catalog_weeks=dict(at_6=ceil(total/20), at_12=ceil(total/80)),
                  shop=shop, shop_count=len(shop), shop_total=sum(t['price'] for t in shop), assumptions='定向可达性和购买力复算，不是群体收益预测；使用 Owner Approved 周奖励参数；商品价格不变')
    lines = ['# 持续推荐周奖励经济复算（Owner Approved）', '',
             '固定原规则及商店价格；已批准参数 12 次、100 成长、100 EXP、80 星砂。',
             '定向可达性与边界分析，不使用生产玩家数据，也不推断真实玩家分布。', '',
             '| 实际有效不同谱面数 | 成长 | 累计 EXP | 累计星砂 | 档位 |',
             '| --- | --- | --- | --- | --- |']
    lines += [f"| {r['plays']} | {r['growth']} | {r['exp']} | {r['sand']} | {r['tiers']} |" for r in rows]
    lines += ['', '每张谱面须有开始后的新游玩和可信周归属。同谱多目标、同周多次游玩不增加次数。', '',
              '| 完成场景 | 原成长 / EXP / 星砂 | 正式成长 / EXP / 星砂 |', '| --- | --- | --- |']
    for item in scenarios:
        old, new = item['old'], item['approved']
        lines.append(f"| {item['name']} | {old['normalized_growth']} / {old['exp']} / {old['sand']} | "
                     f"{new['growth']} / {new['exp']} / {new['sand']} |")
    lines += ['', '旧侧用原估值函数执行同一组完成事实，是边界对照；旧签发器本身还会先裁剪类别任务，不能实际签出 12 张同类任务。'
              '旧单类别场景即使归一化成长到 100，也因类别质量门槛无法领取阶段奖励；'
              '正式模型用真实练习次数取代类别经济门槛。普通与高阶玩家完成同样数量的有效谱面有相同周经济路径。',
              '旧计划中同谱的委托与成长目标可能占两项；正式模型只计一个谱面机会。因此旧 12 项全完成不保证正式模型满额，'
              '上例需要再练习一张有效推荐谱面才能达到 12 次。该差异已由 Owner 批准。', '',
              '## 活跃度与购买力', '',
              f"实际可购买商品取自打包目录 TITLES，共 {len(shop)} 件、总价 {sum(t['price'] for t in shop):,} 星砂；不读取旧 rules.shop。",
              f'从零余额购买整套商品，每周6次需 {ceil(total/20)} 周，每周12次需 {ceil(total/80)} 周。',
              '每周 3/6/9/10/12 次分别到 25/50/75/83/100 成长、10/25/45/70/100 EXP、10/20/35/55/80 星砂。',
              '满额年理论上界为 5200 EXP、4160 星砂，与原 52 个满额周相同；单类别路径的实际可领取收益会上升。'
              '未用次数不结转，离线周无新增收入；延迟确认仍消耗原周预算。',
              '以上只计游玩阶段奖励；目标档位、金合格与每周加成见 simulate_goal_rewards.py，会让实际速度更快。', '',
              '| 商店物品 | 原价（不变） | 每周6次的最早可买周 | 每周12次的最早可买周 |',
              '| --- | --- | --- | --- |']
    lines += [f"| {item['name']} | {item['price']} | {ceil(item['price']/20)} | {ceil(item['price']/80)} |" for item in shop]
    lines += ['', '以上购买力从零余额、每周稳定参与且不消费其他物品单独计算；已有资产、历史奖励、'
              '成就定义与商品价格均保留。羁绊沿用原可信类别数组与最多 4 点，超额谱面不新增周经济奖励。', '',
              '基础游玩统一采用固定机会映射；PB、等级、皇冠、专项另记真实事实与永久成就，'
              '不增加经济倍数或额外次数，以避免对新手或高阶玩家设置不可达的类别门槛。', '']
    return json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True)+'\n', '\n'.join(lines)


def write(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    data, review = reports()
    (directory/'continuous-candidate.json').write_text(data, encoding='utf-8')
    (directory/'continuous-candidate.md').write_text(review, encoding='utf-8')
