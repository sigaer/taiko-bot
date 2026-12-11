"""Growth and progress pictures for continuous practice, over display DTOs only."""
from . import copy, parts
from .canvas import BODY, INK, INNER, MARGIN, MINT, MUTED, TEAL, WIDTH


def week(c, screen):
    week = screen.week
    y = parts.header(c, '本周成长', f'{week.start} 至 {week.end} · {week.phase}',
                     '本周成长', str(week.growth), '/ 100') + 40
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

    y += 28
    left = MARGIN
    for text in (f'练习方向 · {screen.focus}', f'练习强度 · {screen.intensity}'):
        left += c.pill(left, y, text, TEAL, MINT, h=52, pad=22) + 16
    y += 76
    y += c.paragraph(MARGIN, y, copy.PREFERENCE_PENDING, 26, MUTED, width=INNER, line=38)
    return y + MARGIN


def settle(c, screen):
    y = parts.header(c, '练习进度', label='新记下的游玩', value=str(screen.notice.completed), unit='次') + 40
    y = parts.bubble(c, y, copy.notice_text(screen.notice))
    return parts.footer(c, y, copy.CONTINUOUS_HINT)


PAGES = {'week': week, 'settle': settle}
