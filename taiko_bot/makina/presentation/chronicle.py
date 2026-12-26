"""Picture layouts for the Taiko legacy pages and the shared journey."""
from . import legacy, parts
from .canvas import (BODY, CARD, HERO_MUTED, HERO_TEXT, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, SAND_INK, SAND_TINT,
                     TEAL, TRACK, WIDTH)
from .collection import paginate
from .parts import WHITE

_LINE = '#E3EAE6'


def _origin(c, y, data, note=''):
    """Where the legacy record starts; the same block opens the overview and the comparison."""
    mark, top = len(c.ops), y
    x, inner = MARGIN + 40, INNER - 80
    y += 40
    y += c.text(x, y, '履历起点', 26, HERO_MUTED, line=36) + 8
    y += c.paragraph(x, y, data.origin, 44, WHITE, 'heavy', inner, line=60, max_lines=2) + 12
    y += c.paragraph(x, y, f'履历建立于 {data.established}', 28, HERO_TEXT, width=inner, line=42)
    if note:
        y += c.paragraph(x, y, note, 28, HERO_TEXT, width=inner, line=42)
    y += 40
    parts.card(c, mark, top, y, 36, fill=TEAL)
    return y


def _metric_tiles(c, y, rows):
    """Two collection counts side by side. Their values are sentences, so they wrap instead of scaling."""
    width = (INNER - 28) / 2
    inner = width - 64
    blocks = [(c.wrap(row.value, 36, 'bold', inner, 2), c.wrap(row.note, 26, 'medium', inner, 2) if row.note else [])
              for row in rows]
    notes = 80 + 50 * max(len(value) for value, _ in blocks) + 8
    height = notes + 38 * max(len(note) for _, note in blocks) + 32
    for index, (row, (value, note)) in enumerate(zip(rows, blocks)):
        x = MARGIN + index * (width + 28)
        c.rect(x, y, width, height, CARD, 32)
        c.text(x + 32, y + 32, c.wrap(row.name, 26, 'medium', inner, 1)[0], 26, MUTED, line=36)
        for number, line in enumerate(value):
            c.text(x + 32, y + 80 + number * 50, line, 36, INK, 'bold', line=50)
        for number, line in enumerate(note):
            c.text(x + 32, y + notes + number * 38, line, 26, MUTED, line=38)
    return y + height


def _metric_rows(c, y, rows):
    mark, top = len(c.ops), y
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    inner = right - x
    y += 12
    for index, row in enumerate(rows):
        if index:
            c.rect(x, y, inner, 2, _LINE)
        y += 24
        if c.measure(row.name, 30, 'bold') + c.measure(row.value, 30) + 24 <= inner:
            c.text(right, y, row.value, 30, BODY, anchor='r', line=44)
            y += c.text(x, y, row.name, 30, INK, 'bold', line=44)
        else:
            y += c.paragraph(x, y, row.name, 30, INK, 'bold', inner, line=44)
            y += c.paragraph(x, y, row.value, 30, BODY, width=inner, line=44)
        y += (c.paragraph(x, y, row.note, 26, MUTED, width=inner, line=38) if row.note else 0) + 24
    y += 12
    parts.card(c, mark, top, y, 32)
    return y


def overview(c, screen):
    data = screen.legacy
    if data.update:
        return _unread(c, screen, '我的太鼓履历')
    y = parts.header(c, '我的太鼓履历', f'{data.source}\n当前成绩观察于 {data.observed}') + 40
    y = _origin(c, y, data)
    if data.metrics[:2]:
        y = _metric_tiles(c, y + 28, data.metrics[:2])
    if data.metrics[2:]:
        y = parts.section(c, y + 40, '皇冠收藏', '通关 · 全连 · 全良') + 20
        y = _metric_rows(c, y, data.metrics[2:])

    done = sum(m.unlocked for m in data.milestones)
    y = parts.section(c, y + 40, '永久履历里程碑', f'已达成 {done} 项')
    families = tuple(dict.fromkeys(m.family for m in data.milestones))
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    if families:
        mark, top = len(c.ops), y + 20
        y = top + 12
        for family in families:
            group = [m for m in data.milestones if m.family == family]
            reached = sum(m.unlocked for m in group)
            y += 24
            c.text(right, y, f'{reached} 阶段已达成', 28, BODY, anchor='r', line=44)
            c.text(x, y, family, 30, INK, 'bold', line=44)
            c.bar(x, y + 56, right - x, reached / len(group))
            y += 72
        y += 36
        parts.card(c, mark, top, y, 32)

    return _journey(c, y + 28, screen) + MARGIN


def _journey(c, y, screen):
    p, x, right = screen.profile, MARGIN + 40, WIDTH - MARGIN - 40
    mark, top = len(c.ops), y
    y = top + 36
    y += c.text(x, y, '与真希奈的共同成长', 26, MUTED, line=36) + 8
    y += c.paragraph(x, y, f'成长等级 {p.level} · 羁绊等级 {p.bond_level}', 36, INK, 'bold', right - x, line=50) + 4
    count = sum(s.unlocked for f in screen.collection.families for s in f.stages)
    y += c.paragraph(x, y, f'共同成长成就 {count} 项 · 成长回忆 {len(screen.collection.memories)} 段', 28, BODY,
                     width=right - x, line=42) + 36
    parts.card(c, mark, top, y, 32, fill=MINT)
    return y


def _unread(c, screen, title):
    y = parts.header(c, title) + 40
    y = parts.note(c, y, *legacy.unread(screen.legacy))
    return _journey(c, y + 28, screen) + MARGIN


def detail(c, screen):
    data = screen.legacy
    if data.update:
        return _unread(c, screen, '履历起点与当前')
    y = parts.header(c, '履历起点与当前', f'当前成绩观察于 {data.observed}') + 40
    y = _origin(c, y, data, legacy.DATES_NOTE)
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    half = (right - x - 28) / 2
    for before, latest in zip(data.baseline_metrics, data.metrics):
        mark, top = len(c.ops), y + 20
        y = top + 32
        y += c.paragraph(x, y, latest.name, 34, INK, 'bold', right - x, line=48) + 12
        c.text(x, y, '起点', 26, MUTED, line=36)
        c.text(x + half + 28, y, '当前', 26, TEAL, 'bold', line=36)
        y += 40
        columns = (c.wrap(before.value, 30, 'bold', half, 2), c.wrap(latest.value, 30, 'bold', half, 2))
        for left, lines, color in zip((x, x + half + 28), columns, (BODY, INK)):
            for number, line in enumerate(lines):
                c.text(left, y + number * 44, line, 30, color, 'bold', line=44)
        y += 44 * max(map(len, columns)) + 8
        y += (c.paragraph(x, y, latest.note, 26, MUTED, width=right - x, line=38) if latest.note else 0) + 32
        parts.card(c, mark, top, y)
    y = parts.section(c, y + 40, '记录范围') + 20
    return parts.note(c, y, data.source, data.comparison + '\n' + legacy.KEPT_NOTE) + MARGIN


def milestones(c, screen):
    rows, label, _ = paginate(screen.legacy.milestones, screen.page_index, 5, '履历成就')
    y = parts.header(c, '太鼓履历里程碑', f'{label} · {legacy.MILESTONE_NOTE}') + 20
    if not rows:
        return parts.note(c, y + 20, legacy.EMPTY_MILESTONES) + MARGIN
    x, right = MARGIN + 32, WIDTH - MARGIN - 32
    for row in rows:
        mark, top = len(c.ops), y + 20
        y = top + 28
        if row.unlocked:
            side = c.pill(right, y, '已达成', TEAL, TRACK, right=True, icon='check')
        else:
            side = c.pill(right, y, '未达成', BODY, NEUTRAL, right=True)
        y += c.text(x, y, c.wrap(row.name, 36, 'bold', right - side - 20 - x, 1)[0], 36, INK, 'bold', line=48)
        y += c.paragraph(x, y, f'{row.family} · {row.goal}', 26, MUTED, width=right - x, line=38)
        if row.title:
            c.pill(x, y + 12, '纪念称号 · ' + row.title, SAND_INK, SAND_TINT, h=44, weight='bold', pad=18,
                   icon='sparkle')
            y += 56
        y += 8 + c.paragraph(x, y + 8, row.status, 28, BODY, width=right - x, line=42) + 28
        parts.card(c, mark, top, y)
    return y + MARGIN


def journey(c, screen):
    p, growth = screen.profile, screen.week.growth
    count = sum(s.unlocked for f in screen.collection.families for s in f.stages)
    y = parts.header(c, '与真希奈的共同成长', legacy.JOURNEY_SUBTITLE) + 40
    y = parts.tiles(c, y, (('成长等级', p.level, ''), ('羁绊等级', p.bond_level, ''))) + 28
    y = parts.tiles(c, y, (('共同成长成就', count, '项'), ('成长回忆', len(screen.collection.memories), '段'))) + 28
    mark, top = len(c.ops), y
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    half = (right - x) / 2
    y += 36
    for left, label, value in ((x, '累计经验', p.experience), (x + half, '累计羁绊', p.bond)):
        c.text(left, y, label, 26, MUTED, line=36)
        c.text(left, y + 44, str(value), 56, INK, 'heavy', line=68)
    y += 140
    c.rect(x, y, right - x, 2, _LINE)
    y += 30
    c.text(right, y, f'{growth} / 100', 30, BODY, anchor='r', line=44)
    c.text(x, y, '本周成长', 30, INK, 'bold', line=44)
    c.bar(x, y + 56, right - x, growth / 100)
    y += 92
    y += c.paragraph(x, y, legacy.GROWTH_NOTE, 26, MUTED, width=right - x, line=38) + 36
    parts.card(c, mark, top, y, 32)
    return parts.bubble(c, y + 28, legacy.JOURNEY_LINE) + MARGIN


PAGES = {'legacy': overview, 'legacy_detail': detail, 'legacy_milestones': milestones, 'journey': journey}
