"""Makina picture layouts. Each one reads display DTOs only and returns the picture height."""
from itertools import groupby

from . import copy
from .canvas import (BODY, CARD, CORAL, CORAL_INK, CORAL_TINT, GROUND, HERO_MUTED, HERO_TEXT, INK, INNER, MARGIN,
                     MINT, MUTED, NEUTRAL, RULE, SAND_INK, SAND_TINT, TEAL, TEAL_SOFT, TRACK, WIDTH)
from .controls import PRACTICE_PAGE_SIZE, listed_practices, practice_page
from .parts import (WHITE, card as _card, eyebrow as _eyebrow, footer as _footer, header as _header,
                    makina as _makina, meta as _meta,
                    note as _note, section as _section, stages as _stages, status as _status)

# section dot, number badge fill, number colour, chip text, chip fill
LEVELS = {
    copy.LEVELS['daily']: (TEAL_SOFT, MINT, TEAL, TEAL, MINT),
    copy.LEVELS['growth']: (TEAL, TEAL, WHITE, TEAL, MINT),
    copy.LEVELS['stretch']: (CORAL, CORAL_TINT, CORAL_INK, CORAL_INK, CORAL_TINT),
}

def generic(c, card):
    """Every page without its own layout: a titled column of cards."""
    y = _header(c, card.title, card.subtitle) + 40
    left = MARGIN + (64 if card.timeline else 0)
    pad, right = 32, WIDTH - MARGIN - 32
    x, inner = left + pad, WIDTH - MARGIN - left - 64
    # In chat the date and the evidence of a breakthrough need to survive
    # the same scale reduction as the title. Other lists keep their sizing.
    experiences = card.timeline and card.title == '共同经历'
    label_size, body_size = (30, 32) if experiences else (26, 28)
    dots = []
    for panel in card.panels:
        mark, top = len(c.ops), y
        y += pad
        reserved = 0
        if panel.status:
            fg, bg = (TEAL, TRACK) if panel.complete else (BODY, NEUTRAL)
            reserved = c.pill(right, y, panel.status, fg, bg, right=True, icon='check' if panel.complete else None) + 16
        head = c.paragraph(x, y + 5, panel.label, label_size, MUTED, width=inner - reserved,
                           line=label_size + 12) if panel.label else 0
        y += max(head + 10 if head else 0, 60 if reserved else 0)
        if panel.title:
            y += c.paragraph(x, y, panel.title, 38, INK, 'bold', inner, line=52)
        if panel.body:
            y += 8 + c.paragraph(x, y + 8, panel.body, body_size, BODY, width=inner, line=body_size + 14)
        if panel.progress:
            value, target = panel.progress
            c.bar(x, y + 20, inner, value / target if target else 0)
            y += 36
        y += pad
        c.ops.insert(mark, ('rect', left, top, WIDTH - MARGIN, y, 28, CARD, None, 0))
        dots.append(top + 52)
        y += 20
    if card.timeline and dots:
        if len(dots) > 1:  # a single entry has nothing to connect; a zero-height rail cannot be drawn
            c.rect(MARGIN + 14, dots[0], 4, dots[-1] - dots[0], RULE, 2)
        for center in dots:
            c.circle(MARGIN + 16, center, 12, TEAL, GROUND, 3)
    return y - 20 + MARGIN


def home(c, screen):
    if screen.companion:
        from .companion_layout import front
        return front(c, screen)
    p, week = screen.profile, screen.week
    titles = screen.collection.titles
    equipped = next((t.name for t in titles if t.equipped), '')
    c.rect(0, 0, WIDTH, 440, TEAL)
    c.circle(866, 260, 300, outline='#2F7267', width=2)
    c.circle(866, 260, 210, outline='#3A8073', width=2)
    c.rect(0, 440, WIDTH, 20000, GROUND)
    c.circle(866, 260, 150, MINT)
    if _makina() is not None:
        c.image(770, 96, 192, 312, _makina())
    # The name stays clear of the outer ring and the portrait on the right.
    _eyebrow(c, 48, 600 - MARGIN, color=HERO_MUTED, name_color=WHITE, rule=TEAL_SOFT)
    c.text(MARGIN, 90, '真希奈', 76, WHITE, 'heavy', line=92)
    y = 202
    if equipped:
        c.pill(MARGIN, y, equipped, SAND_INK, SAND_TINT, h=56, size=30, weight='bold', pad=24, icon='sparkle')
        y += 84
    c.paragraph(MARGIN, y, copy.home_line(week), 30, HERO_TEXT, width=600, line=46, max_lines=3)

    y = 480
    half = (INNER - 28) / 2
    for index, (label, level, progress, needed, word, fill, track) in enumerate((
            ('成长等级', p.level, p.progress, p.needed, '本级经验', TEAL, TRACK),
            ('羁绊等级', p.bond_level, p.bond_progress, p.bond_needed, '本级羁绊', CORAL, CORAL_TINT))):
        x = MARGIN + index * (half + 28)
        c.rect(x, y, half, 312, CARD, 32)
        c.text(x + 36, y + 36, label, 28, MUTED, line=40)
        c.text(x + 36, y + 106, 'Lv', 40, MUTED, 'bold', line=100)
        c.text(x + 36 + c.measure('Lv', 40, 'bold') + 12, y + 84, str(level), 96, INK, 'heavy', line=100)
        c.bar(x + 36, y + 204, half - 72, 1 if needed is None else (progress / needed if needed else 0), fill, track)
        c.text(x + 36, y + 236, '已满级' if needed is None else f'{word} {progress} / {needed}', 26, BODY, line=36)
    y += 312 + 28

    third = (INNER - 56) / 3
    unlocked = sum(s.unlocked for f in screen.collection.families for s in f.stages)
    owned = sum(bool(t.acquired) for t in titles)
    for index, (label, value, unit) in enumerate((('可用星砂', p.sand, ''), ('已解锁成就', unlocked, '项'), ('我的收藏', owned, '件'))):
        x = MARGIN + index * (third + 28)
        c.rect(x, y, third, 190, CARD, 32)
        c.text(x + 32, y + 32, label, 26, MUTED, line=36)
        left = x + 32
        if not unit:
            c.sparkle(left + 22, y + 114, 44)
            left += 56
        c.text(left, y + 78, str(value), 64, INK, 'heavy', line=72)
        if unit:
            c.text(left + c.measure(str(value), 64, 'heavy') + 10, y + 90, unit, 28, MUTED, line=72)
    y += 190 + 28

    mark, top = len(c.ops), y
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    inner = right - x
    y += 40
    c.text(x, y, '本周成长', 34, INK, 'bold', line=46)
    tail = c.measure('/ 100', 34) + 10
    c.text(right, y + 12, '/ 100', 34, MUTED, anchor='r', line=80)
    c.text(right - tail, y, str(week.growth), 72, INK, 'heavy', anchor='r', line=80)
    used = c.paragraph(x, y + 50, f'{week.start} 至 {week.end} · {week.phase}', 26, MUTED, width=inner - 280, line=36)
    y += max(80, 50 + used) + 28
    y = _stages(c, x, y, inner, week)
    if screen.continuous:
        y += 24
        y += c.paragraph(x, y, f'本周奖励机会 {screen.opportunities_used}/{screen.opportunities_limit} · '
                         f'剩余 {max(0, screen.opportunities_limit-screen.opportunities_used)} 次',
                         28, BODY, width=inner, line=42)
    y += 32
    used = c.pill(x, y, f'练习方向 · {screen.focus}', TEAL, MINT, h=52, pad=22)
    c.pill(x + used + 16, y, f'练习强度 · {screen.intensity}', TEAL, MINT, h=52, pad=22)
    y += 52 + 24
    if screen.continuous:
        y += c.paragraph(x, y, copy.PREFERENCE_PENDING, 26, MUTED, width=inner, line=38)
    y += 24
    _card(c, mark, top, y, 32)
    return _footer(c, y, copy.HOME_HINT.replace('本周练习', '持续练习') if screen.continuous else copy.HOME_HINT)


def _practice(c, y, row, badge_fill, badge_text, position):
    mark, top = len(c.ops), y
    x, right = MARGIN + 32, WIDTH - MARGIN - 32
    number = str(position)
    c.circle(x + 36, top + 68, 36, badge_fill)
    c.text(x + 36, top + 32, number, 34 if len(number) < 3 else 28 if len(number) == 3 else 22, badge_text, 'heavy',
           anchor='m', line=72)
    side = _status(c, right, top + 32, row.status)
    tx = x + 96
    width = right - side - 24 - tx
    y = top + 32
    y += c.paragraph(tx, y, row.chart.name or copy.MISSING_CHART, 40, INK, 'bold', width, 52)
    y += c.paragraph(tx, y, _meta(row.chart, row.category), 26, MUTED, width=width, line=38) + 16
    y += c.paragraph(tx, y, row.goal, 30, BODY, width=width, line=44)
    y += 32
    _card(c, mark, top, y)
    return y


def _practice_list(c, y, rows, empty):
    if not rows:
        y = _note(c, y + 40, '', empty)
    position = 0
    for label, group in groupby(rows, key=lambda row: row.level):
        group = list(group)
        dot, badge_fill, badge_text = LEVELS.get(label, LEVELS[copy.LEVELS['growth']])[:3]
        y = _section(c, y + 40, label, f'{len(group)} 项', dot)
        for row in group:
            position += 1
            y = _practice(c, y + 20, row, badge_fill, badge_text, position)
    return y


def practices(c, screen):
    rows, week = practice_page(screen), screen.week
    y = _header(c, '本周练习', f'{week.start} 至 {week.end} · 共 {len(rows)} 项', '本周成长', str(week.growth), '/ 100')
    return _footer(c, _practice_list(c, y, rows, copy.EMPTY_PRACTICES), '')


def commissions(c, screen):
    rows, total = practice_page(screen), len(listed_practices(screen))
    label = copy.pages_label(screen.page_index, total, PRACTICE_PAGE_SIZE)
    y = _header(c, '本周委托', label, '本周成长', str(screen.week.growth), '/ 100')
    y = _practice_list(c, y, rows, label if total else copy.EMPTY_PRACTICES)
    return _footer(c, y, '')


PAGES = {'home': home, 'practices': practices, 'commissions': commissions}
