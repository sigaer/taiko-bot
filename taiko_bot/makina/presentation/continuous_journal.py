"""Growth and progress pictures for continuous practice, over display DTOs only."""
from . import copy, parts, companion_layout
from .canvas import (BODY, CORAL, INK, INNER, MARGIN, MINT, MUTED, SAND_INK, SAND_TINT, TEAL, TEAL_SOFT, TRACK,
                     WIDTH)


def week(c, screen):
    week = screen.week
    y = parts.header(c, '本周成长', f'{week.start} 至 {week.end} · {week.phase}',
                     '成长值', str(week.growth), '/ 100') + 40
    x, inner = MARGIN + 40, INNER - 80
    mark, top = len(c.ops), y
    y += 36
    c.text(x, y, '成长阶段', 34, INK, 'bold', line=46)
    reached = '已到达「' + copy.stage_name(week.stage) + '」' if week.stage else '还没领取阶段奖励'
    c.text(WIDTH - MARGIN - 40, y, reached, 26, TEAL if week.stage else MUTED, anchor='r', line=46)
    y = parts.stages(c, x, y + 70, inner, week) + 36
    parts.card(c, mark, top, y, 32)

    y = parts.section(c, y + 40, '本周奖励机会') + 20
    y = parts.tiles(c, y, (('已使用', screen.opportunities_used, '次'),
                          ('剩余', max(0, screen.opportunities_limit - screen.opportunities_used), '次'))) + 28
    mark, top = len(c.ops), y
    y += 36
    c.text(x, y, f'每周 {screen.opportunities_limit} 次', 30, INK, 'bold', line=44)
    y += 60
    c.bar(x, y, inner, screen.opportunities_used / screen.opportunities_limit if screen.opportunities_limit else 0)
    y += 36
    for text in (copy.CONTINUOUS_NOTE, copy.WEEK_RULE):
        y += c.paragraph(x, y, text, 26, BODY, width=inner, line=38) + 16
    y += 20
    parts.card(c, mark, top, y, 32)

    if screen.bonus:
        y = _bonus(c, y + 40, screen.bonus)

    y += 28
    left = MARGIN
    for text in (f'练习方向 · {screen.focus}', f'练习强度 · {screen.intensity}'):
        left += c.pill(left, y, text, TEAL, MINT, h=52, pad=22) + 16
    y += 76
    y += c.paragraph(MARGIN, y, copy.PREFERENCE_PENDING, 26, MUTED, width=INNER, line=38)
    return y + MARGIN


def _bonus(c, y, bonus):
    """What each level pays, then the week's extras with the earned ones ticked."""
    x, right, inner = MARGIN + 40, WIDTH - MARGIN - 40, INNER - 80
    y = parts.section(c, y, '目标奖励', f'本周 {bonus.earned} / {bonus.cap}') + 20
    mark, top = len(c.ops), y
    y += 32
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
    y += 20
    for text in (copy.BONUS_NOTE, copy.GOLD_NOTE):
        y += c.paragraph(x, y, text, 26, BODY, width=inner, line=38) + 12
    y += 20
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


def settle(c, screen):
    if screen.companion:
        return companion_layout.front(c, screen)
    y = parts.header(c, '练习进度', label='新记下的游玩', value=str(screen.notice.completed), unit='次') + 40
    y = parts.bubble(c, y, copy.notice_text(screen.notice))
    return parts.footer(c, y, copy.CONTINUOUS_HINT)


PAGES = {'week': week, 'settle': settle, 'chat': companion_layout.front, 'suggestions': companion_layout.suggestions}
