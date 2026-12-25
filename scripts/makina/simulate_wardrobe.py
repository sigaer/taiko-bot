"""Deterministic wardrobe economy: python scripts/makina/simulate_wardrobe.py > reports/makina/r2-round2-economy.md

Fixed weekly incomes from the long-term design. This checks prices against income; it is not a forecast of real players.
"""
from math import ceil
from pathlib import Path
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[2])]

from taiko_bot.makina import wardrobe_catalog as shelf  # noqa: E402
from taiko_bot.makina.collection_catalog import TITLES  # noqa: E402
from taiko_bot.makina.reward_weeks import WEEK  # noqa: E402

INCOMES = {26: '每周 3 张，1 个适当', 61: '每周 6 张，三档各 1 个', 108: '每周 12 张，6 个轻松', 162: '每周 12 张，6 个挑战',
           215: '每周 12 张，目标封顶、加成拿满'}
OLD = tuple(t for t in TITLES if t.price)
PRICED = tuple(i for i in shelf.ITEMS if i.price)
START = shelf.THEMES[0].start
CHEAPEST = min(t.price for t in OLD)


def weeks_to(price, income):
    """Weeks from an empty balance; the first week has no consecutive-week bonus of 5."""
    return ceil((price + 5) / income)


def choose(style, week, owned):
    """The next piece this buyer saves for."""
    now = START + week * WEEK
    items = [i for i in PRICED if i.id not in owned and shelf.started(i, now)]
    titles = [t for t in OLD if t.id not in owned]
    season = shelf.current(now)
    if style == 'theme':
        rows = sorted(items, key=lambda i: (not (season and i.theme == season.number), not i.theme, i.price, i.number))
        rows += sorted(titles, key=lambda t: t.price)
    elif style == 'cheap':
        rows = sorted((*items, *titles), key=lambda i: (i.price, i.number))
    else:  # one outfit first, then the cheapest piece
        outfits = sorted((i for i in items if i.kind == 'outfit'), key=lambda i: i.price)
        worn = any(i.kind == 'outfit' and i.id in owned for i in PRICED)
        rows = (outfits if not worn else []) + sorted(items, key=lambda i: (i.price, i.number)) + titles
    return rows[0] if rows else None


def play(income, style, weeks, *, pause=()):
    """Buy the chosen piece as soon as it is affordable. pause lists weeks without practice."""
    sand, spent, peak, first, owned = -5, 0, 0, None, {}
    complete = {}
    for week in range(weeks):
        sand += 0 if week in pause else income
        while (item := choose(style, week, owned)) and sand >= item.price:
            sand -= item.price
            spent += item.price
            owned[item.id] = week + 1
            first = first or week + 1
        peak = max(peak, sand)
        for theme in shelf.THEMES:
            if theme.number not in complete and all(part.id in owned for part in theme.parts):
                complete[theme.number] = week + 1
    active = sum(week not in pause for week in range(weeks))
    if spent + sand != income * active - 5:
        raise ValueError('balance does not reconcile')
    return dict(owned=len(owned), spent=spent, sand=sand, peak=peak, first=first, complete=complete)


def report():
    permanent = [i for i in shelf.PERMANENT]
    seasonal = sum(t.bundle.price for t in shelf.THEMES)
    total = sum(t.price for t in OLD) + sum(i.price for i in permanent) + seasonal
    out = ['# 第二轮装扮经济复算', '',
           '由 `scripts/makina/simulate_wardrobe.py` 生成。收入沿用长期策划的五档稳定周收入，首周少 5 星砂，不改变任何星砂产出。'
           '这里只核对价格与收入的关系，不代表真实玩家的购买意愿，也不能证明留存改善。', '',
           '## 商品总量', '', '| 范围 | 件数 | 星砂 |', '|---|---:|---:|',
           f'| 原有称号（原价不变） | {len(OLD)} | {sum(t.price for t in OLD):,} |',
           f'| 常驻装扮 | {len(permanent)} | {sum(i.price for i in permanent):,} |']
    out += [f'| 第 {t.number} 季 · {t.name} | {len(t.parts)} | {t.bundle.price:,} |' for t in shelf.THEMES]
    out += [f'| 合计 | {len(OLD) + len(PRICED)} | {total:,} |', '',
            '套装价格等于单件原价之和，没有折扣，已有的部分直接扣除。成长礼物和羁绊礼物共 '
            f'{len(shelf.GIFTS)} 件，不出售。', '',
            '## 第一次兑换要等多久', '', '从零余额开始，只攒这一件。', '',
            f'| 周收入 | 练习情景 | 最便宜的称号 {CHEAPEST} | 最便宜的配色 120 | 边框 200 | 背景 300 | 服装 800 | 第一季整套 2,040 |',
            '|---:|---|---:|---:|---:|---:|---:|---:|']
    for income, scene in INCOMES.items():
        out.append(f'| {income} | {scene} | ' + ' | '.join(
            f'{weeks_to(price, income)} 周' for price in (CHEAPEST, 120, 200, 300, 800, 2040)) + ' |')
    names = {'theme': '先买当季主题', 'cheap': '从便宜的买起', 'outfit': '先攒一件服装'}
    for weeks, label in ((12, '12 周'), (26, '半年'), (52, '一年')):
        out += ['', f'## {label}', '', '| 周收入 | 买法 | 首次兑换 | 收藏件数 | 已花 | 余额 | 期间最高余额 | 集齐的主题 |',
                '|---:|---|---:|---:|---:|---:|---:|---|']
        for income in INCOMES:
            for style, name in names.items():
                r = play(income, style, weeks)
                done = '、'.join(f'{shelf.THEME[n].name}（第 {w} 周）' for n, w in r['complete'].items()) or '无'
                first = f"第 {r['first']} 周" if r['first'] else '未发生'
                out.append(f"| {income} | {name} | {first} | {r['owned']} | {r['spent']:,} | {r['sand']} | {r['peak']} | {done} |")
    out += ['', '## 中断、补购与余额堆积', '']
    away = play(108, 'theme', 52, pause=range(8, 24))
    out.append(f"- 周收入 108，中间停 16 周再回来：一年后收藏 {away['owned']} 件，集齐 "
               + ('、'.join(f'{shelf.THEME[n].name}（第 {w} 周）' for n, w in away['complete'].items()) or '0 套')
               + '。停下来的那一季在档案商店按原价补齐，没有额外代价。')
    for income in INCOMES:
        finish = next((w for w in range(1, 53 * 20) if income * w - 5 >= total), None)
        out.append(f'- 周收入 {income}：买齐目前全部 {total:,} 星砂的商品要 {finish} 周（约 {finish / 52:.1f} 年）。')
    steady = play(215, 'theme', 52)
    out += [f"- 收入最高的玩家一年内最高余额 {steady['peak']} 星砂，没有买无可买。第 {shelf.THEMES[-1].number} 季在 "
            f'{(shelf.THEMES[-1].end - START) // WEEK} 周后结束，之后需要新的主题内容，否则高收入玩家的余额会开始堆积。', '',
            '## 结论与待复核', '',
            f'- 最低收入的玩家第 {weeks_to(CHEAPEST, 26)} 周能换第一枚称号，第 {weeks_to(120, 26)} 周能换第一套配色。'
            f'服装要 {weeks_to(800, 26)} 周，偏久，所以表情、边框和免费礼物承担前期的变化。',
            f'- 12 周内只有周收入 {min(i for i in INCOMES if i * 12 - 5 >= 2040)} 及以上能集齐 2,040 星砂的主题。'
            '主题不下架、不涨价，低收入玩家可以跨季慢慢补。',
            '- 价格取自长期策划的候选区间。上线后先看首次兑换等待、兑换后的装备率和余额分布，再决定是否调整下一季的价格。', '']
    return '\n'.join(out)


if __name__ == '__main__':
    print(report(), end='')
