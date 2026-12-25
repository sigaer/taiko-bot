"""Adopted weekly bond rule against the old and the plain new rule. Offline arithmetic, no accounts.

Run python3 -B -m scripts.makina.simulate_bond_r2 from a source checkout. The same
BondWeek.value that settlement pays from produces every adopted number below.
"""
from itertools import product
import os

from scripts.makina.simulate_bond import Practice, SCENARIOS
from taiko_bot.makina.bond_catalog import GIFTS, STAGES, TABLES
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.weekly_budget import BondWeek

RULE = TABLES[0]
NONE = Practice(0, 0, 0)
ONE, TWO = Practice(1, 1, 1), Practice(2, 2, 2)
RICH_ONE, RICH_TWO = Practice(1, 4, 4), Practice(2, 5, 5)
FOCUS, MIXED, FULL = Practice(6, 1, 1), Practice(6, 3, 3), Practice(12, 5, 5)
# A repeating pattern of natural weeks. Synthetic shapes, not observed player shares.
PROFILES = (
    ('每周 1 张，只回访', (ONE,)),
    ('每两周 1 张，只回访', (ONE, NONE)),
    ('每周 2 张，两种方向', (TWO,)),
    ('每周 1 张，四种成长', (RICH_ONE,)),
    ('每周 2 张，五种成长', (RICH_TWO,)),
    ('每周 3 张，单方向专练', (Practice(3, 1, 1),)),
    ('每周 6 张，单方向专练', (FOCUS,)),
    ('每周 6 张，三种方向', (MIXED,)),
    ('每周 12 张，五种方向', (FULL,)),
    ('练 8 周、停 8 周，6 张三种方向', (MIXED,) * 8 + (NONE,) * 8),
    ('卡关：5 周单张回访，第 6 周达成长期目标', (ONE,) * 5 + (Practice(1, 2, 2, True),)),
)
HORIZONS = (12, 26, 52, 104)


def points(sample, rules):
    old = sample.current(rules)
    week = BondWeek(sample.charts, frozenset(range(sample.credited_directions)), frozenset(range(sample.directions)),
                    sample.long_challenge)
    adopted = week.value(dict(rules, weekly_bond=RULE))
    if adopted != min(RULE['cap'], max(old, sample.proposed())):
        raise AssertionError('settlement and simulation disagree')
    return old, sample.proposed(), adopted


def space():
    """Every combination of counts, a superset of the reachable ones, with charts beyond the last threshold."""
    for charts, directions, long in product(range(1, 14), range(1, 6), (False, True)):
        for credited in range(directions + 1):
            yield Practice(charts, credited, directions, long)


def reach(pattern, index, thresholds, stage, rules, limit=520):
    total = 0
    for week in range(limit):
        total += points(pattern[week % len(pattern)], rules)[index]
        if total >= thresholds[stage - 1]:
            return str(week + 1)
    return '—'


def tables():
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        raise RuntimeError('请在独立 QA 环境中复算')
    rules = load_rules()
    old_steps, new_steps = rules['bond_thresholds'], RULE['thresholds']
    every = [points(sample, rules) for sample in space()]
    less_new = sum(new < old for old, new, _ in every)
    more = sum(adopted > old for old, _, adopted in every)
    if any(adopted < old or adopted < new for old, new, adopted in every):
        raise AssertionError('采用方案出现减益')
    lines = [f'枚举 1 至 13 张谱面、0 至 5 种名额内方向、1 至 5 种全部方向、有无长期挑战，共 {len(every)} 种周事实。'
             f'单独使用新规则有 {less_new} 种低于旧规则，采用方案 0 种。采用方案高于旧规则的有 {more} 种，其余相同。'
             '枚举范围大于实际可达范围，这是组合数，不是玩家占比。', '',
             '### 同一周的三种算法', '',
             '| 合成情景 | 旧规则 | 仅新规则 | 采用方案 | 采用 − 旧 |', '|---|---:|---:|---:|---:|']
    for label, sample in SCENARIOS:
        old, new, adopted = points(sample, rules)
        lines.append(f'| {label} | {old} | {new} | {adopted} | {f"+{adopted - old}" if adopted > old else 0} |')
    lines += ['', '### 从零开始的长期累计', '',
              '每格依次为旧规则、仅新规则、采用方案。周数是自然周，包含模式中的空周。', '',
              '| 每周模式 | ' + ' | '.join(f'{n} 周' for n in HORIZONS) + ' |', '|---|' + '---:|' * len(HORIZONS)]
    for label, pattern in PROFILES:
        cells = []
        for horizon in HORIZONS:
            totals = [sum(points(pattern[w % len(pattern)], rules)[i] for w in range(horizon)) for i in range(3)]
            cells.append(' / '.join(map(str, totals)))
        lines.append(f'| {label} | ' + ' | '.join(cells) + ' |')
    lines += ['', '### 首次到达阶段的自然周', '',
              '旧列用旧规则和旧门槛，新列用采用方案和新门槛。破折号表示十年内到不了。', '',
              '| 每周模式 | Lv.2 旧 → 新 | Lv.3 旧 → 新 | Lv.5 旧 → 新 | Lv.10 旧 → 新 |', '|---|---:|---:|---:|---:|']
    for label, pattern in PROFILES:
        lines.append(f'| {label} | ' + ' | '.join(
            f'{reach(pattern, 0, old_steps, stage, rules)} → {reach(pattern, 2, new_steps, stage, rules)}'
            for stage in (2, 3, 5, 10)) + ' |')
    lines += ['', '### 切换周对已有点数的影响', '',
              '| 阶段 | 旧门槛 | 新门槛 | 切换时直接进入的点数 | 随阶段送达 |', '|---|---:|---:|---:|---|']
    for stage, old, new in zip(STAGES, old_steps, new_steps, strict=True):
        gift = next((g.name for g in GIFTS if g.track == 'bond' and g.level == stage.level), '')
        lines.append(f"| {stage.level} {stage.name} | {old} | {new} | {f'{new}–{old - 1}' if new < old else '—'} | "
                     f"故事 {stage.level}{'、' + gift if gift else ''} |")
    return '\n'.join(lines)


if __name__ == '__main__':
    print(tables())
