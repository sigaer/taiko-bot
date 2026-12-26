"""Growth and progress pictures for continuous practice, over display DTOs only."""
from taiko_bot.practice_status import GOLDEN, REACHED

from . import copy, parts, companion_layout
from .canvas import (BODY, CORAL, INK, INNER, MARGIN, MINT, MUTED, RULE, SAND_INK, SAND_TINT, TEAL, TEAL_SOFT, TRACK,
                     WIDTH)


def week(c, screen):
    from .continuous import corrected_allowance
    week = screen.week
    y = parts.header(c, '本周成长', f'{week.start} 至 {week.end} · {week.phase}',
                     '本周成长值', str(week.growth), '/ 100') + 40
    x, inner = MARGIN + 40, INNER - 80
    mark, top = len(c.ops), y
    y += 36
    c.text(x, y, '成长阶段', 34, INK, 'bold', line=46)
    reached = '已到达「' + copy.stage_name(week.stage) + '」' if week.stage else '还没到第一个阶段'
    c.text(WIDTH - MARGIN - 40, y, reached, 26, TEAL if week.stage else MUTED, anchor='r', line=46)
    y = parts.stages(c, x, y + 70, inner, week) + 36
    parts.card(c, mark, top, y, 32)

    y = parts.section(c, y + 40, '本周奖励机会') + 20
    y = parts.tiles(c, y, (('已使用', screen.opportunities_used, '次'),
                          ('剩余', max(0, screen.opportunities_limit - screen.opportunities_used), '次'))) + 28
    mark, top = len(c.ops), y
    y += 36
    c.text(x, y, f'每周 {screen.opportunities_limit} 次', 30, INK, 'bold', line=44)
    full = screen.opportunities_used >= screen.opportunities_limit
    note = '名额已满，进步和回忆照常记录' if full else '同一张谱面一周只占一次'
    c.text(x + inner, y, note, 28, TEAL, 'bold', anchor='r', line=44)
    y += 60
    c.bar(x, y, inner, screen.opportunities_used / screen.opportunities_limit if screen.opportunities_limit else 0)
    y += 52
    if correction := corrected_allowance(week):
        y += c.paragraph(x, y, correction, 28, BODY, width=inner, line=42) + 24
    parts.card(c, mark, top, y, 32)

    if screen.bonus:
        y = _bonus(c, y + 40, screen.bonus)

    y += 28
    left = MARGIN
    for text in (f'练习方向 · {screen.focus}', f'练习强度 · {screen.intensity}'):
        left += c.pill(left, y, text, TEAL, MINT, h=52, pad=22) + 16
    y += 76
    y += c.paragraph(MARGIN, y, copy.PREFERENCE_PENDING, 26, MUTED, width=INNER, line=38)

    y = parts.section(c, y + 40, copy.RULES) + 20
    for text in copy.week_rules(bool(screen.bonus)):
        y += c.paragraph(MARGIN, y, text, 28, BODY, width=INNER, line=42) + 16
    return y - 16 + MARGIN


def _bonus(c, y, bonus):
    """What each level pays, then the week's extras with the earned ones ticked."""
    x, right, inner = MARGIN + 40, WIDTH - MARGIN - 40, INNER - 80
    y = parts.section(c, y, '目标奖励') + 20
    mark, top = len(c.ops), y
    y += 32
    c.text(x, y, '本周已得', 28, BODY, line=56)
    left = x + c.measure('本周已得', 28) + 18
    c.text(left, y, f'+{bonus.earned}', 44, SAND_INK, 'heavy', line=56)
    c.text(right, y, f'每周最多 +{bonus.cap}', 26, MUTED, anchor='r', line=56)
    y += 72
    c.rect(x, y, inner, 2, RULE)
    y += 22
    columns = right - 210, right
    for column, label in zip(columns, ('达成', copy.GOLD)):
        c.text(column, y, label, 26, MUTED, anchor='r', line=36)
    c.text(x, y, '经验和星砂同额', 26, MUTED, line=36)
    y += 44
    for (level, reached, gold), color in zip(bonus.levels, (TEAL_SOFT, TEAL, CORAL)):
        c.circle(x + 10, y + 34, 10, color)
        c.text(x + 36, y, level, 34, INK, 'bold', line=68)
        c.text(columns[0], y, f'+{reached}', 40, INK, 'heavy', anchor='r', line=68)
        c.text(columns[1], y, f'+{gold}', 40, SAND_INK, 'heavy', anchor='r', line=68)
        y += 68
    y += 28
    parts.card(c, mark, top, y, 32)

    y = parts.section(c, y + 40, '本周加成', f'{sum(e.done for e in bonus.extras)} / {len(bonus.extras)}') + 20
    mark, top = len(c.ops), y
    y += 24
    for extra in bonus.extras:
        side = (c.pill(right, y + 14, f'已获得 +{extra.amount}', TEAL, TRACK, right=True, icon='check') if extra.done else
                c.pill(right, y + 14, f'+{extra.amount}', SAND_INK, SAND_TINT, right=True, weight='bold'))
        c.text(x, y, extra.name + '  ' + extra.progress, 32, INK, 'bold', line=42)
        note = extra.condition if extra.done else (extra.hint or extra.condition)
        y += 58 + c.paragraph(x, y + 40, note, 26, MUTED, width=inner - side - 24, line=36)
    y += 8
    parts.card(c, mark, top, y, 32)
    return y


def practices(c, screen):
    from .continuous import SECTIONS, practice_groups
    y = parts.header(c, '持续练习 · ' + SECTIONS[screen.page][0],
                     f'第 {screen.page_index} 页 · 共 {screen.practice_total} 张谱面') + 40
    for goals in practice_groups(screen):
        y = _practice(c, y, goals) + 24
    return y - 24 + MARGIN


def _practice(c, y, goals):
    """One chart. Open goals carry the same two tags as the suggestion page, the rest stay small below."""
    from .continuous import practice_meta, rewarded
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    head, mark, top = goals[0], len(c.ops), y
    y += 32
    done = sum(row.progress_label in (REACHED, GOLDEN) for row in goals)
    side = c.pill(right, y + 2, f'已达成 {done} 项', TEAL, TRACK, right=True, icon='check') + 20 if done else 0
    y += c.paragraph(x, y, head.chart.name or copy.chart_line(head.chart), 38, INK, 'heavy', right - x - side, 52, 2)
    if head.chart.name:
        y += c.text(x, y, parts.meta(head.chart), 26, MUTED, line=38)
    for index, row in enumerate(goals):
        y += 18
        if index:
            c.rect(x, y, right - x, 2, RULE)
            y += 18
        y += c.paragraph(x, y, practice_meta(row), 26, TEAL if rewarded(row) else MUTED, 'bold', right - x, 38) + 6
        if rewarded(row):
            for label, value, color, fill in (('普通目标', row.goal, TEAL, MINT),
                                              (copy.GOLD, row.gold.partition(' · ')[2], SAND_INK, SAND_TINT)):
                c.pill(x, y, label, color, fill, weight='bold')
                y += max(48, c.paragraph(x + 164, y, value, 30, INK, 'bold', right - x - 164, 48)) + 10
        else:
            y += c.paragraph(x, y, row.goal, 28, BODY, width=right - x, line=42)
        if row.measurement:
            y += c.paragraph(x, y, row.measurement, 28, BODY, width=right - x, line=42)
        if rewarded(row) and row.reward:
            y += c.paragraph(x, y, row.reward, 28, SAND_INK, 'bold', right - x, 42)
    for note in dict.fromkeys(row.reference_note for row in goals if row.reference_note):
        y += 12 + c.paragraph(x, y + 12, note, 27, MUTED, width=right - x, line=40)
    if head.group_size > len(goals):
        y += 14 + c.text(x, y + 14, f'另有 {head.group_size - len(goals)} 个更早的目标', 26, MUTED, line=38)
    y += 32
    parts.card(c, mark, top, y, 32)
    return y


def settle(c, screen):
    if screen.companion:
        return companion_layout.front(c, screen)
    y = parts.header(c, '练习进度', label='新记下的游玩', value=str(screen.notice.completed), unit='次') + 40
    y = parts.bubble(c, y, copy.notice_text(screen.notice))
    return parts.footer(c, y, copy.CONTINUOUS_HINT)


PAGES = {'practices': practices, 'commissions': practices, 'archived_practices': practices, 'week': week, 'settle': settle, 'chat': companion_layout.front, 'suggestions': companion_layout.suggestions}
