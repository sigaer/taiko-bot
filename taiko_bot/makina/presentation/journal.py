"""Picture layouts for preferences, the weekly plan, progress checks, the profile and the growth records."""
from ..adaptive import CONFIG
from . import copy, parts
from .canvas import (BODY, CARD, CORAL, CORAL_TINT, INK, INNER, MARGIN, MINT, MUTED, TEAL, TEAL_SOFT, TRACK, WIDTH)
from .controls import listed_practices
from .parts import WHITE

_SHARES = (TEAL_SOFT, TEAL, CORAL)
_DROPPED = (copy.STATUS['replaced'], copy.STATUS['invalid'], copy.STATUS['abandoned'])


def preferences(c, screen):
    y = parts.header(c, '练习偏好', copy.PREFERENCES_NOTE, '本周替换机会', str(screen.exchanges_left), '次')
    y = parts.section(c, y + 40, '练习方向') + 4
    names = tuple(CONFIG['focus'])
    column = max((c.measure(name, 34, 'bold') for name in names), default=0) + 28
    for name in names:
        y += 16
        current = name == screen.focus
        c.rect(MARGIN, y, INNER, 104, CARD, 24, TEAL if current else None, 4 if current else 0)
        c.text(MARGIN + 32, y, name, 34, TEAL if current else INK, 'bold', line=104)
        side = c.pill(WIDTH - MARGIN - 28, y + 28, '当前', WHITE, TEAL, weight='bold', pad=18, right=True,
                      icon='check') if current else 0
        text = c.wrap(copy.FOCUS_NOTES.get(name, ''), 28, 'medium', INNER - 92 - column - side, 1)[0]
        c.text(MARGIN + 32 + column, y, text, 28, BODY, line=104)
        y += 104

    y = parts.section(c, y + 40, '任务强度') + 20
    options = tuple(CONFIG['intensities'].items())
    width = (INNER - 20 * (len(options) - 1)) / len(options)
    notes = [c.wrap(copy.INTENSITY_NOTES.get(name, ''), 26, 'medium', width - 56, 3) for name, _ in options]
    height = 150 + 38 * max(map(len, notes))
    for index, ((name, shares), lines) in enumerate(zip(options, notes)):
        x, current = MARGIN + index * (width + 20), name == screen.intensity
        c.rect(x, y, width, height, CARD, 24, TEAL if current else None, 4 if current else 0)
        c.text(x + 28, y + 28, name, 34, TEAL if current else INK, 'bold', line=46)
        if current:
            c.circle(x + width - 50, y + 51, 22, TEAL)
            c.check(x + width - 50, y + 51, 26, WHITE)
        left, room = x + 28, width - 56 - 4 * (len(shares) - 1)
        for share, color in zip(shares, _SHARES):
            part = room * share / sum(shares)
            c.rect(left, y + 92, part, 14, color, 7)
            left += part + 4
        for row, line in enumerate(lines):
            c.text(x + 28, y + 122 + row * 38, line, 26, BODY, line=38)
    y += height + 20
    left = MARGIN
    for label, color in zip(copy.LEVELS.values(), _SHARES):
        c.circle(left + 9, y + 19, 9, color)
        c.text(left + 28, y, label, 26, MUTED, line=38)
        left += 28 + c.measure(label, 26) + 28
    hint = {'focus': copy.FOCUS_PROMPT, 'intensity': copy.INTENSITY_PROMPT}.get(screen.page, copy.PREFERENCES_HINT)
    return parts.footer(c, y + 38, hint)


def _stage_card(c, y, week):
    mark, top = len(c.ops), y
    x, inner = MARGIN + 40, INNER - 80
    y += 36
    c.text(x, y, '成长阶段', 34, INK, 'bold', line=46)
    reached = '已到达「' + copy.stage_name(week.stage) + '」' if week.stage else '还没领取阶段奖励'
    c.text(x + inner, y, reached, 26, TEAL if week.stage else MUTED, 'bold' if week.stage else 'medium', anchor='r',
           line=46)
    y = parts.stages(c, x, y + 70, inner, week) + 36
    parts.card(c, mark, top, y, 32)
    return y


def _week_header(c, title, week):
    return parts.header(c, title, f'{week.start} 至 {week.end} · {week.phase}', '本周成长', str(week.growth), '/ 100')


def week(c, screen):
    rows = [row for row in screen.practices if row.status not in _DROPPED]
    y = _stage_card(c, _week_header(c, '本周计划', screen.week) + 40, screen.week)
    y = parts.section(c, y + 40, '本周练习', f'{len(rows)} 项') + 20
    mark, top = len(c.ops), y
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    y += 12
    for label, color in zip(copy.LEVELS.values(), _SHARES):
        group = [row for row in rows if row.level == label]
        done = sum(row.status == copy.STATUS['completed'] for row in group)
        y += 24
        c.circle(x + 10, y + 23, 10, color)
        c.text(x + 36, y, label, 32, INK, 'bold', line=46)
        if group:
            c.text(right, y, f'已完成 {done} / {len(group)}', 28, BODY, anchor='r', line=46)
            c.bar(x, y + 60, right - x, done / len(group), color, CORAL_TINT if color == CORAL else TRACK)
            y += 76
        else:
            c.text(right, y, '暂无适合的练习', 26, MUTED, anchor='r', line=46)
            y += 46
    y += 36
    parts.card(c, mark, top, y, 32)
    y += 28
    left = MARGIN
    for text in (f'练习方向 · {screen.focus}', f'任务强度 · {screen.intensity}', f'替换机会 · {screen.exchanges_left} 次'):
        left += c.pill(left, y, text, TEAL, MINT, h=52, pad=22) + 16
    return parts.footer(c, y + 52, copy.HOME_HINT)


def _meter(c, y, label, level, progress, needed, word, total_label, total, fill=TEAL, track=TRACK):
    mark, top = len(c.ops), y
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    y += 36
    c.text(x, y, label, 28, MUTED, line=40)
    c.text(right, y, total_label, 28, MUTED, anchor='r', line=40)
    y += 48
    c.text(x, y + 22, 'Lv', 40, MUTED, 'bold', line=100)
    c.text(x + c.measure('Lv', 40, 'bold') + 12, y, str(level), 96, INK, 'heavy', line=100)
    c.text(right, y + 18, str(total), 56, INK, 'heavy', anchor='r', line=100)
    y += 120
    c.bar(x, y, right - x, 1 if needed is None else (progress / needed if needed else 0), fill, track)
    y += 32
    y += c.text(x, y, '已满级' if needed is None else f'{word} {progress} / {needed}', 26, BODY, line=36) + 36
    parts.card(c, mark, top, y, 32)
    return y


def _tiles(c, y, values, height=190):
    """Equal tiles of (label, value, unit)."""
    width = (INNER - 28 * (len(values) - 1)) / len(values)
    for index, (label, value, unit) in enumerate(values):
        x = MARGIN + index * (width + 28)
        c.rect(x, y, width, height, CARD, 32)
        c.text(x + 32, y + 32, label, 26, MUTED, line=36)
        c.text(x + 32, y + 78, str(value), 64, INK, 'heavy', line=72)
        if unit:
            c.text(x + 32 + c.measure(str(value), 64, 'heavy') + 10, y + 90, unit, 28, MUTED, line=72)
    return y + height


def settle(c, screen):
    p = screen.profile
    y = _week_header(c, '练习进度', screen.week) + 40
    cheer = copy.settle_cheer(screen)
    if cheer:
        y = parts.bubble(c, y, cheer) + 28
    rows = listed_practices(screen)
    count = {key: sum(row.status == copy.STATUS[key] for row in rows) for key in ('completed', 'accepted', 'offered')}
    y = _tiles(c, y, tuple((copy.STATUS[key], count[key], '项') for key in count)) + 28
    y = _stage_card(c, y, screen.week) + 28
    y = _meter(c, y, '成长等级', p.level, p.progress, p.needed, '本级经验', '累计经验', p.experience)
    return y + MARGIN


def growth(c, screen):
    p, titles = screen.profile, screen.collection.titles
    y = parts.header(c, '成长档案', '一路积累的成长', '可用星砂', str(p.sand), icon=True) + 40
    y = _meter(c, y, '成长等级', p.level, p.progress, p.needed, '本级经验', '累计经验', p.experience) + 28
    unlocked = sum(s.unlocked for f in screen.collection.families for s in f.stages)
    y = _tiles(c, y, (('已解锁成就', unlocked, '项'), ('我的收藏', sum(bool(t.acquired) for t in titles), '件'),
                      ('羁绊等级', p.bond_level, ''))) + 28
    equipped = next((t.name for t in titles if t.equipped), '')
    mark, top = len(c.ops), y
    c.text(MARGIN + 40, y + 36, '当前称号', 28, MUTED, line=40)
    if equipped:
        parts.plate(c, MARGIN + 40, y + 92, INNER - 80, 132, equipped, 'owned', 44)
        y += 264
    else:
        y += 84 + c.text(MARGIN + 40, y + 84, '未装备', 40, INK, 'bold', line=56) + 36
    parts.card(c, mark, top, y, 32)
    return y + MARGIN


def bond(c, screen):
    p = screen.profile
    y = parts.header(c, '我们的羁绊') + 40
    y = _meter(c, y, '羁绊等级', p.bond_level, p.bond_progress, p.bond_needed, '本级羁绊', '累计羁绊', p.bond,
               CORAL, CORAL_TINT)
    return parts.bubble(c, y + 28, copy.BOND_LINE) + MARGIN


def _records(c, screen, title, rows, total, command, empty, body):
    label = copy.pages_label(screen.page_index, total)
    y = parts.header(c, title, label) + 40
    if not rows:
        return parts.note(c, y, '', label if total else empty) + MARGIN
    y = parts.timeline(c, y, rows, body)
    more = screen.page_index * 6 < total
    return parts.footer(c, y, f'发送「makina {command} {screen.page_index + 1}」翻看更早的记录。' if more else '')


def _chart(c, x, y, width, chart):
    if chart is None:
        return y
    return y + c.paragraph(x, y, copy.chart_line(chart), 26, MUTED, width=width, line=38, max_lines=2)


def history(c, screen):
    def body(c, x, y, width, row):
        y += c.paragraph(x, y, row.description, 30, INK, 'bold', width, line=44)
        return _chart(c, x, y, width, row.chart)
    return _records(c, screen, '成长记录', screen.history, screen.history_total, '历史', copy.HISTORY_EMPTY, body)


def rewards(c, screen):
    def body(c, x, y, width, row):
        y += c.paragraph(x, y, row.label, 30, INK, 'bold', width, line=44)
        y = _chart(c, x, y, width, row.chart)
        values = copy.gains(row)
        return parts.gains(c, x, y + 16, width, values) if values else y
    return _records(c, screen, '本周收获', screen.rewards, screen.rewards_total, '奖励', copy.REWARDS_EMPTY, body)


PAGES = {'preferences': preferences, 'focus': preferences, 'intensity': preferences, 'week': week,
         'settle': settle, 'growth': growth, 'bond': bond, 'history': history, 'rewards': rewards}
