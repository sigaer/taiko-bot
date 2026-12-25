"""R2.1 offline comparison. No runtime registration, database paths or writes.

Run python3 -B -m scripts.makina.simulate_bond from a source checkout.
The synthetic integration checks also exercise observe() on a Ledger snapshot.
"""
from dataclasses import dataclass
import json
from math import ceil
import os

from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.reward_weeks import week_start

STAGES = (
    (0, '初次见面'), (3, '渐渐熟悉'), (8, '练习伙伴'), (16, '默契萌芽'), (28, '值得信赖'),
    (44, '心有灵犀'), (64, '一路同行'), (88, '重要的伙伴'), (115, '不变的约定'), (145, '长久的陪伴'),
)
THRESHOLDS = tuple(value for value, _ in STAGES)


@dataclass(frozen=True)
class Practice:
    """Counts after deduplicating charts and underlying behavior categories."""
    charts: int
    credited_directions: int
    directions: int
    long_challenge: bool = False

    def current(self, rules):
        # weekly_budget.award_weeks freezes this array per cycle. Never use
        # the retired mission valuation, or take the latest policy for old weeks.
        values = rules['bond_by_behavior_count']
        return values[min(self.credited_directions, len(values) - 1)] if self.credited_directions else 0

    def proposed(self, *, credited_only=False):
        if not self.charts:
            return 0
        kinds = self.credited_directions if credited_only else self.directions
        return sum(self.charts >= n for n in (1, 3, 6)) + int(kinds >= 3 or self.long_challenge)


@dataclass(frozen=True)
class Comparison:
    week: int
    grace_end: int
    facts: Practice
    current: int
    paid: int

    def additional(self, *, first_week, now, previous_total=0):
        """What remains in a hypothetical transition, for this account/week only.

        previous_total is the total already recognized for this week in a replay.
        A stable reward-week cutoff also handles old facts that arrive late.
        """
        if first_week != week_start(first_week):
            raise ValueError('切换点须为上海时间周一零时')
        if now < self.grace_end:
            return 0
        due = self.current if self.week < first_week else self.facts.proposed()
        return max(0, due - max(self.paid, previous_total))


def observe(conn, player, week):
    """Read a single synthetic account-week. Legacy imports are not new plays."""
    from taiko_bot.makina.shared_experience import long_challenges

    args = (player, week)
    cycle = conn.execute('SELECT rules,grace_end FROM cycle WHERE player=? AND week=?', args).fetchone()
    if not cycle:
        return None
    rules = json.loads(cycle['rules'])
    paid = conn.execute('SELECT COALESCE(SUM(bond),0) FROM reward WHERE player=? AND week=?', args).fetchone()[0]
    credited = set()
    for behaviors, in conn.execute('SELECT behaviors FROM weekly_reward_opportunity WHERE player=? AND week=? '
                                   'AND slot IS NOT NULL AND event_id IS NOT NULL', args):
        credited.update(json.loads(behaviors))
    # A legacy-paid slot can coexist with a new verified play of that chart.
    # Only the latter proves attendance, even when it cannot spend a slot.
    charts = {chart for chart, in conn.execute(
        "SELECT DISTINCT chart FROM practice_event WHERE player=? AND reward_week=? AND kind='play'", args)}
    # Same direction vocabulary as achievements.variety_week. One PB + flag
    # is just score_growth. Later confirmed growth can add a direction even
    # though the original chart/week opportunity is immutable.
    allowed = rules['categories'].keys() - {'commission'}
    directions, targets = set(), set()
    for chart, kind, raw, target in conn.execute("""
        SELECT chart,kind,spec,target_id FROM practice_event WHERE player=? AND reward_week=?
        AND kind IN ('play','goal','growth-pb','growth-flag','growth-crown')""", args):
        if chart not in charts:
            continue
        spec = json.loads(raw)
        behavior = spec.get('behavior_category', spec['category'])
        if behavior in allowed:
            directions.add(behavior)
        if kind == 'goal':
            targets.add(target)
    long = bool(targets and targets.intersection(long_challenges(conn, player, week)))
    facts = Practice(len(charts), len(credited), len(directions), long)
    return Comparison(week, cycle['grace_end'], facts, facts.current(rules), paid)


SCENARIOS = (
    ('只有查询或休息', Practice(0, 0, 0)),
    ('只回访一张谱面', Practice(1, 1, 1)),
    ('一张谱面多次练习，后续才有 PB 和新皇冠', Practice(1, 1, 3)),
    ('一张谱面完成专项、回访、分数与皇冠成长', Practice(1, 4, 4)),
    ('一张谱面，30 天后达成刷分目标', Practice(1, 2, 2, True)),
    ('两张谱面覆盖五类行为', Practice(2, 5, 5)),
    ('三张专练同一方向', Practice(3, 1, 1)),
    ('三张谱面覆盖五类行为', Practice(3, 5, 5)),
    ('五张谱面覆盖四类行为', Practice(5, 4, 4)),
    ('六张专练同一方向', Practice(6, 1, 1)),
    ('六张回访，后续在同谱补出 PB 与皇冠', Practice(6, 1, 3)),
    ('六张谱面覆盖三类行为', Practice(6, 3, 3)),
    ('六张谱面覆盖三类且有长期挑战', Practice(6, 3, 3, True)),
    ('十二张谱面覆盖五类行为', Practice(12, 5, 5)),
    ('第十三张才补足第三类行为', Practice(13, 2, 3)),
)


def _waits(points, thresholds):
    if not points:
        return '—'
    return ' / '.join(str(ceil(thresholds[n - 1] / points)) for n in (2, 5, 10))


def tables():
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        raise RuntimeError('请在独立 QA 环境中复算')
    rules = load_rules()
    old_thresholds = rules['bond_thresholds']
    lines = [
        '## 同一周事实的两种估值',
        '',
        '| 合成情景 | 张数 | 名额内 / 全部方向 | 现行 | 候选 | 变化 | 候选仅看名额内方向 |',
        '|---|---:|---:|---:|---:|---:|---:|',
    ]
    for label, sample in SCENARIOS:
        old, new = sample.current(rules), sample.proposed()
        change = f'{new - old:+d}' if new != old else '0'
        lines.append(f'| {label} | {sample.charts} | {sample.credited_directions} / {sample.directions} | '
                     f'{old} | {new} | {change} | {sample.proposed(credited_only=True)} |')
    lines += [
        '',
        '## 从零起步，稳定练习到羁绊 Lv.2 / Lv.5 / Lv.10 的活跃周数',
        '',
        '各行假设每个活跃周都有同样的新增证据。破折号表示按此速度无法解锁。周数按门槛向上取整，'
        '不含宽限期和等待同步的日历时间。',
        '',
        '| 每个活跃周 | 现行周点 → 候选周点 | 现行周数 | 候选周数 | 52 个活跃周累计点数，现行 → 候选 |',
        '|---|---:|---:|---:|---:|',
    ]
    for label, sample in SCENARIOS:
        if not sample.charts or sample.long_challenge or sample.credited_directions != sample.directions:
            continue
        old, new = sample.current(rules), sample.proposed()
        lines.append(f'| {label} | {old} → {new} | {_waits(old, old_thresholds)} | '
                     f'{_waits(new, THRESHOLDS)} | {52 * old} → {52 * new} |')
    lines += [
        '',
        '## 保留原有点数时的等级变化',
        '',
        '| 等级 | 候选阶段 | 原门槛 | 新门槛 | 因此提前进入该级的既有点数区间 |',
        '|---:|---|---:|---:|---:|',
    ]
    for number, (old, (new, stage)) in enumerate(zip(old_thresholds, STAGES, strict=True), 1):
        promoted = f'{new}–{old - 1}' if new < old else '—'
        lines.append(f'| {number} | {stage} | {old} | {new} | {promoted} |')
    return '\n'.join(lines)


if __name__ == '__main__':
    print(tables())
