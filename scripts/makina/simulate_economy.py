"""Generate the reproducible offline Makina R0.1.1 economic review."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from .cohorts import load_scenarios
from .metrics import collect
from .rules import load_rules


PROFILES = {'newcomer': '新手', 'casual': '轻度', 'regular': '普通', 'active': '活跃',
            'advanced': '高阶', 'veteran': '曲库老玩家', 'returning': '回归', 'optimizer': '极限优化'}
CATEGORIES = {'replay': '回访', 'discovery': '探索', 'score_growth': '突破',
              'specialist': '专项', 'crown': '皇冠', 'commission': '委托'}
CSV_NAMES = {'weekly': 'weekly-distribution', 'economy': 'economy-12-26-52',
             'tasks': 'task-quality', 'timing': 'milestones'}
DEFAULT_DIR = Path(__file__).resolve().parents[2] / 'reports' / 'makina'


def pct(n, total):
    return f'{100 * n / total:.1f}%' if total else '—'


def p50_week(value, horizon):
    return str(value) if value is not None else f'>{horizon}'


def table(lines, columns, rows):
    lines += ['| ' + ' | '.join(columns) + ' |', '| ' + ' | '.join(['---'] * len(columns)) + ' |']
    lines.extend('| ' + ' | '.join(map(str, row)) + ' |' for row in rows)
    lines.append('')


def review_gate(summary, rules):
    novice, casual, regular, active = (summary[k] for k in ('newcomer', 'casual', 'regular', 'active'))
    result = []
    first, second = [tier['growth'] for tier in rules['tiers'][:2]]
    result.append(('新手在线周成长中位数到 T1', f"成长中位 {novice['online_growth_p50']}，实发中位 T{novice['online_tier_p50']}",
                   novice['online_growth_p50'] >= first and novice['online_tier_p50'] >= 1))
    for label, stats, key in [('轻度多数在线周获 T1–T3', casual, 'earned_t1_t3'),
                              ('普通多数在线周获 T2–T4', regular, 'earned_t2_t4')]:
        count, n = stats[key], stats['online']
        result.append((label, f'{count}/{n}（{pct(count, n)}）', count * 2 > n))
    result.append(('活跃可达 T4，满档周少于一半',
                   f"T4+ {pct(active['earned_t4_plus'], active['online'])}，T5 {pct(active['earned_t5'], active['online'])}",
                   active['earned_t4_plus'] > 0 and active['earned_t5'] * 2 < active['online']))
    for profile in ('advanced', 'veteran'):
        rows = summary[profile]
        median = rows['scarce_growth_p50']
        tier_median = rows['scarce_tier_p50']
        observed = ('无样本' if not rows['scarce_weeks'] else
                    f"{rows['scarce_weeks']} 个在线成员周，成长中位 {median}，实发中位 T{tier_median}")
        result.append((f'{PROFILES[profile]}的探索、皇冠均不可用时，中位成长到 T2', observed,
                       median is not None and median >= second and tier_median >= 2))
    invalid_perfect = sum(row['unearned_perfect'] for row in summary.values())
    result.append(('满档均来自可发全部档位且原始预算全部完成的周', f'例外 {invalid_perfect}', invalid_perfect == 0))
    optimizer = summary['optimizer']
    result.append(('重复行为的合成对照增益', f"{optimizer['abuse_attempts']} 次试探，增益合计 {optimizer['abuse_gain_sum']}",
                   optimizer['abuse_attempts'] > 0 and optimizer['abuse_gain_sum'] == 0))
    returning = summary['returning']
    result.append(('离线资产保持，回归首周可获得成长',
                   f"{returning['offline_weeks']} 个离线成员周，资产变化 {returning['offline_changed']}。"
                   f"回归首周 {returning['return_with_growth']}/{returning['return_weeks']} 人获得成长",
                   returning['offline_weeks'] > 0 and returning['offline_changed'] == 0
                   and returning['return_with_growth'] > 0))
    negative = sum(row['negative_income_weeks'] for row in summary.values())
    result.append(('周 EXP、羁绊和星砂收入无负数', f'负收入成员周 {negative}', negative == 0))
    return result


def make_report(rules, scenarios, tables, summary, checks):
    tiers = rules['tiers']
    horizon = max(scenarios['horizons'])
    members = scenarios['members']
    grade = '通过' if all(ok for _, _, ok in checks) else '未通过'
    timing = {(r['profile'], r['metric'], r['target']): r['week_p50'] for r in tables['timing']}
    economy = {(r['profile'], r['week']): r for r in tables['economy']}
    lines = [
        '# MY MAKINA R0.1.1 经济模拟', '',
        f"**数值模拟 Gate {grade}。** 使用规则 `{rules['version']}`、画像 `{scenarios['version']}`、"
        f"固定种子 `{scenarios['seed']}`。每种画像 {members} 名合成成员，"
        f"共 {len(summary)*members} 人、{sum(row['member_weeks'] for row in summary.values()):,} 个成员周。"
        '三个观察期来自同一条个人路径的前缀。', '',
        '## 首阶段验收', '',
        '按规格把“通常”解释为超过半数在线成员周。在线周包含任务池不足的周。'
        'T1–T5 指实际可发的最高周奖励档。高阶公平性单独考察同时缺少探索和皇冠目标的在线周。', '']
    table(lines, ['预设条件', '观测结果', '判定'],
          [(name, value, '通过' if passed else '未通过') for name, value, passed in checks])
    lines += ['## 玩家画像与周奖励', '',
              '下表列出期初曲库覆盖与六类任务的基础完成概率。每周先按画像抽取可用候选，'
              '再应用合成证据来源、下架、个人与周活跃度条件。委托若绑定同一基础目标，就共享该目标的证据。'
              '回归画像继承普通画像的行为参数。各画像人数相同，无法据此估计真实玩家构成。', '']
    table(lines, ['画像', '期初已记录谱', '期初未记录谱', *[CATEGORIES[k] for k in scenarios['categories']]],
          [(PROFILES[p], scenario['baseline_charts'], scenario['unplayed_charts'],
            *[f'{100*x:.0f}%' for x in scenario['complete']]) for p, scenario in scenarios['profiles'].items()])
    lines += ['下表按画像汇总整个观察期。分母含离线周，每行的五个比例依次表示至少获得对应档的成员周占比。'
              '分位数使用最近秩，P50 为较低中位数。逐画像、逐周的样本数、周期质量计数、'
              '原始预算和所得点数、归一化成长、三种周收入 P50/P90/最大值以及每档实发比例见周分布 CSV。', '']
    growth_rows = []
    for profile, row in summary.items():
        rates = ' / '.join(pct(row[f"tier_{tier['growth']}_n"], row['member_weeks']) for tier in tiers)
        growth_rows.append((PROFILES[profile], row['raw_cap_p50'], row['normalized_growth_p50'], rates,
                            row['exp_p50'], f"{row['sand_p50']} / {row['sand_p90']} / {row['sand_max']}",
                            row['bond_p50']))
    table(lines, ['画像', '原始上限 P50', '归一成长 P50', 'T1 / T2 / T3 / T4 / T5',
                  'EXP P50', '星砂 P50 / P90 / 最大', '羁绊 P50'], growth_rows)

    lines += ['## 任务可用性与质量', '',
              '不可用率的分母是在线成员周，分子是该类无有效签发目标的周。'
              '重复、失效、完成三列以签发任务数为分母，详细分类计数见任务质量 CSV。'
              '重复指同类别、谱面、目标类型在前一日历周已签发，皇冠还须目标阶段相同。'
              '失效指签发后目标下架，完成指达成有效目标。空分母以横线表示。', '']
    task_rows = []
    for profile in summary:
        categories = {r['category']: r for r in tables['tasks'] if r['profile'] == profile}
        issued = sum(row['issued'] for row in categories.values())
        unavailable = [pct(categories[k]['unavailable_weeks'], categories[k]['online_weeks']) for k in CATEGORIES]
        rates = [pct(sum(row[k] for row in categories.values()), issued) for k in ('repeated', 'invalid', 'completed')]
        task_rows.append((PROFILES[profile], *unavailable, *rates))
    table(lines, ['画像', *CATEGORIES.values(), '重复', '失效', '完成'], task_rows)

    lines += ['## 星砂余额与消费', '',
              '同一人同时核算两种选择。存砂路径保留全部收入。购齐路径在每个在线周结算后，'
              '按价格升序购买所有当周负担得起的未拥有商品，每件只购一次。'
              '两个余额均从零开始。当前成就的星砂收入为零。下表均为余额中位数，期末分布 CSV 另含 P90、最大值及全购人数。', '']
    rows = []
    for profile in summary:
        checkpoints = [economy[profile, week] for week in scenarios['horizons']]
        balances = [f"{r['saved_sand_p50']} / {r['after_shop_p50']}" for r in checkpoints]
        rows.append((PROFILES[profile], *balances, pct(checkpoints[-1]['all_bought_n'], members)))
    table(lines, ['画像', *[f'第{week}周 存砂 / 购后' for week in scenarios['horizons']], f'第{horizon}周已全购'], rows)

    levels = [('level', r['target']) for r in tables['timing'] if r['profile'] == 'regular' and r['metric'] == 'level']
    bonds = [('bond', r['target']) for r in tables['timing'] if r['profile'] == 'regular' and r['metric'] == 'bond']
    lines += ['## 等级、羁绊与单件购买力', '',
              f'下表为全画像首次达到时的周数 P50，未达者计入分母。`>{horizon}` 表示观察期内达成人数不足一半。'
              '里程碑 CSV 另含达成人数、最早周和 P90，空周数表示截至观察末该分位仍未达到。', '']
    table(lines, ['画像', *[f'Lv.{n}' for _, n in levels], *[f'羁绊{n}' for _, n in bonds]],
          [(PROFILES[p], *[p50_week(timing[p, metric, target], horizon) for metric, target in levels + bonds])
           for p in summary])
    lines += ['每件商品的首次可买周使用存砂路径单独测量。依次买齐时每件商品的实际购买周见里程碑 CSV 中的 `purchased` 行。', '']
    table(lines, ['永久商品', '价格', *[PROFILES[p] for p in summary]],
          [(item['name'], item['price'], *[p50_week(timing[p, 'affordable', item['id']], horizon) for p in summary])
           for item in rules['shop']])

    total_price = sum(item['price'] for item in rules['shop'])
    first_item = min(rules['shop'], key=lambda item: (item['price'], item['id']))
    full_exp = sum(t['exp'] for t in tiers)
    cap_exp = sum(rules['exp_base'] + level * rules['exp_step'] for level in range(rules['level_cap'] - 1))
    first_week = p50_week(timing['casual', 'affordable', first_item['id']], horizon)
    active = economy['active', horizon]
    lines += ['## 校准建议与解释边界', '',
              f"- **等级。** 普通画像到 Lv.10 的中位时间为 {p50_week(timing['regular','level','10'],horizon)} 周。"
              f"满档周 {full_exp} EXP，Lv.{rules['level_cap']} 需要 {cap_exp} EXP，"
              f"连续满档也至少需要 {(cap_exp+full_exp-1)//full_exp} 周。"
              '先用早期等级的实际文字内容验证成长节奏，再评审长线节点。',
              f"- **羁绊。** 普通画像到羁绊 Lv.5 的中位时间为 {p50_week(timing['regular','bond','5'],horizon)} 周，"
              f"到 Lv.10 为 {p50_week(timing['regular','bond','10'],horizon)} 周。"
              '应在影子期复核可证明类别的多样性。类别不足会延迟关系内容解锁。',
              f"- **星砂与价格。** 轻度画像首次负担得起「{first_item['name']}」的中位时间为 {first_week} 周。"
              f"整店总价 {total_price} 星砂。活跃画像第 {horizon} 周已全购 {active['all_bought_n']}/{members} 人，"
              f"购后余额中位 {active['after_shop_p50']}、P90 {active['after_shop_p90']}。"
              '现有货架一旦购齐便没有后续支出。建议先验证玩家对永久文字内容的选择，再决定是否扩充货架或调整价格。'
              '购买模型假设每件都买，商品吸引力和玩家对等待时长的接受度仍需实际反馈。',
              '- **证据与公平。** 画像文件定义行为与候选可用性的合成假设。实际来源覆盖率、推荐动作供给、'
              '领取并发和跨账号隔离需后续独立验证。本报告中的概率不能解释为玩家个人成功率。', '',
              '## 复算', '',
              '在本候选工作树根目录，使用仓库既有内存隔离 QA 包装执行 '
              '`python -m scripts.makina.simulate_economy --output-dir <QA输出目录>`。'
              '按相同规则、场景和种子生成的五个文件可以逐字节比较。', '',
              '配置见 [数值规则](../../config/makina/rules.v1.json) 与 [合成画像](../../scripts/makina/scenarios.v1.json)。'
              '计数及分布见 [每周分布](r0.1.1-weekly-distribution.csv)、[期末余额](r0.1.1-economy-12-26-52.csv)、'
              '[任务质量](r0.1.1-task-quality.csv) 与 [里程碑](r0.1.1-milestones.csv)。', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    rules, scenarios = load_rules(), load_scenarios()
    tables, summary = collect(rules, scenarios)
    checks = review_gate(summary, rules)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        path = args.output_dir / f'r0.1.1-{CSV_NAMES[name]}.csv'
        with path.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)
    report = make_report(rules, scenarios, tables, summary, checks)
    (args.output_dir / 'r0.1.1-simulation.md').write_text(report, encoding='utf-8')
    for name, value, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {value}")
    return 0 if all(ok for _, _, ok in checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
