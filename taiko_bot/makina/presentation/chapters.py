"""The chapter card, the anniversary letter and the long comparison. Display values only."""
from dataclasses import dataclass, field

from . import copy, parts
from .canvas import (BODY, CARD, CORAL, CORAL_INK, CORAL_TINT, GROUND, HERO_MUTED, HERO_TEXT, INK, INNER, MARGIN, MINT,
                     MUTED, RULE, SAND, SAND_TEXT, SAND_TINT, TEAL, TEAL_SOFT, WIDTH)
from .models import Card, ChartDisplay, Panel, RenderedReply

Controls = tuple[tuple[str, str], ...]
PAPER, PAPER_LINE, PAPER_EDGE, LANE = '#FFFBF1', '#EFE4CB', '#E6D3A8', '#17463F'
X, ROOM = MARGIN + 40, INNER - 80
RIGHT = WIDTH - MARGIN - 40


@dataclass(frozen=True, slots=True)
class Beat:
    """One week or month on the lane. size 0 has no record; 1 to 3 grow with it."""
    label: str
    size: int
    ahead: bool
    text: str
    year: int | None = None


@dataclass(frozen=True, slots=True)
class Keepsake:
    chart: ChartDisplay
    date: str
    result: str
    detail: str
    labels: str
    number: int | None


@dataclass(frozen=True, slots=True)
class Favorite:
    chart: ChartDisplay
    text: str


@dataclass(frozen=True, slots=True)
class Stride:
    chart: ChartDisplay
    before: int
    after: int
    date: str


@dataclass(frozen=True, slots=True)
class Season:
    name: str
    theme: str
    reason: str
    period: str
    status: str
    running: bool
    beats: tuple[Beat, ...]
    figures: tuple[tuple[str, int, str], ...]
    favorite: Favorite | None
    moments: tuple[Keepsake, ...]
    strides: tuple[Stride, ...]
    facts: tuple[str, ...]
    habits: tuple[str, ...]
    voice: str
    empty: str
    revised: str
    end: str
    controls: Controls
    shared: bool = False


@dataclass(frozen=True, slots=True)
class Essay:
    name: str
    title: str
    period: str
    paragraphs: tuple[str, ...]
    controls: Controls


@dataclass(frozen=True, slots=True)
class Letter:
    name: str
    period: str
    date: str
    opening: tuple[str, ...]
    body: tuple[str, ...]
    private: tuple[str, ...]
    beats: tuple[Beat, ...]
    moments: tuple[Keepsake, ...]
    strides: tuple[Stride, ...]
    voice: str
    closing: tuple[str, ...]
    revised: str
    controls: Controls
    shared: bool = False


@dataclass(frozen=True, slots=True)
class Beginning:
    title: str
    text: str
    first: Keepsake | None
    note: str
    controls: Controls


@dataclass(frozen=True, slots=True)
class Pair:
    chart: ChartDisplay
    since: str
    before: int
    until: str
    after: int
    changes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Comparison:
    heading: str
    sheet: str
    rows: tuple[Pair, ...]
    habits: tuple[tuple[str, str], ...]
    voice: str
    empty: tuple[str, str]
    controls: Controls


@dataclass(frozen=True, slots=True)
class HabitPage:
    lead: str
    body: str
    lines: tuple[tuple[str, str], ...]
    controls: Controls


@dataclass(frozen=True, slots=True)
class Notice:
    """A period that has nothing to show yet, and where to go instead."""
    title: str
    lead: str
    body: str
    controls: Controls = field(default=())


# --- transcript -------------------------------------------------------------------------------------------------

def _join(*values):
    return '\n'.join(filter(None, values))


def _moment_panel(row):
    link = f'回忆卡 {row.number}「makina 回忆卡 {row.number}」' if row.number else ''
    return Panel(row.date, copy.chart_line(row.chart), _join(row.result, row.detail, row.labels, link))


def _stride_text(row):
    return f'{copy.chart_line(row.chart)}\n{row.before:,} → {row.after:,} 分（+{row.after - row.before:,}）\n{row.date}'


def _beats_text(beats):
    return '、'.join(beat.text for beat in beats if beat.text)


def _season_card(d):
    panels = [Panel('', d.theme, _join(d.reason, d.status))]
    if d.empty:
        panels.append(Panel('', '', d.empty))
    if d.figures:
        panels.append(Panel('这一章留下了', '', _join(' · '.join(f'{label} {value} {unit}' for label, value, unit in d.figures),
                                                *d.facts)))
    elif d.facts:
        panels.append(Panel('', '', _join(*d.facts)))
    beats = _beats_text(d.beats)
    if beats:
        panels.append(Panel('每周的鼓点', '', beats))
    if d.favorite:
        panels.append(Panel('常客', copy.chart_line(d.favorite.chart), d.favorite.text))
    if d.moments:
        panels.append(Panel('值得回看的瞬间', ''))
        panels.extend(map(_moment_panel, d.moments))
    if d.strides:
        panels.append(Panel('走得最远的一步', '', '\n'.join(map(_stride_text, d.strides))))
    if d.habits:
        panels.append(Panel('最近的节奏', '', _join(*d.habits)))
    panels.append(Panel('真希奈', '', d.voice))
    if d.revised:
        panels.append(Panel('', '', d.revised))
    return Card(f'真希奈 · {d.name}', d.period, tuple(panels))


def _letter_card(d):
    panels = [Panel('', '', _join(d.voice, *d.opening, *d.body, *(() if d.shared else d.private)))]
    beats = _beats_text(d.beats)
    if beats:
        panels.append(Panel('每月的鼓点', '', beats))
    if d.moments:
        panels.append(Panel('信里的练习片段', ''))
        panels.extend(map(_moment_panel, d.moments))
    if d.strides:
        panels.append(Panel('这一年的最佳变化', '', '\n'.join(map(_stride_text, d.strides))))
    panels.append(Panel('', '', _join(*d.closing, '真希奈', d.date)))
    if d.revised:
        panels.append(Panel('', '', d.revised))
    return Card(f'真希奈 · {d.name}的信', d.period, tuple(panels))


def _pair_panel(row):
    gain = f'（+{row.after - row.before:,}）' if row.after > row.before else ''
    return Panel('', copy.chart_line(row.chart), _join(f'开始记录 {row.since} · {row.before:,} 分',
                                                     f'现在 {row.until} · {row.after:,} 分{gain}', ' · '.join(row.changes)))


HABIT_NOTE = '按本周和前三周的练习与回看记录整理。可以随时关闭。'


def _card(d):
    if isinstance(d, Season):
        return _season_card(d)
    if isinstance(d, Letter):
        return _letter_card(d)
    if isinstance(d, Essay):
        return Card(f'真希奈 · {d.name}随笔', d.period, (Panel('', d.title, '\n'.join(d.paragraphs)), Panel('', '', '真希奈')))
    if isinstance(d, Beginning):
        return Card('真希奈 · ' + d.title, '', (Panel('', '', d.text), *((_moment_panel(d.first),) if d.first else ()),
                                             Panel('', '', d.note)))
    if isinstance(d, Comparison):
        panels = [Panel('', '', _join(d.voice, d.sheet))] if d.voice or d.sheet else []
        panels += map(_pair_panel, d.rows)
        if not d.rows:
            panels.append(Panel('', *d.empty))
        if d.habits:
            panels.append(Panel('最近的节奏', '', _join(*(f'{text}（{basis}）' for text, basis in d.habits), HABIT_NOTE)))
        return Card('真希奈 · 成长对照', d.heading, tuple(panels))
    if isinstance(d, HabitPage):
        return Card('真希奈 · 习惯提示', '', (Panel('', d.lead, d.body), *(Panel('', text, '依据 ' + basis)
                                                                   for text, basis in d.lines)))
    return Card('真希奈 · ' + d.title, '', (Panel('', d.lead, d.body),))


def render(screen):
    card = _card(screen.feature)
    return RenderedReply(card.transcript(), getattr(screen.feature, 'controls', ()), card, '', screen)


def share_panels(card):
    page = _card(card)
    return (Panel('', page.title.removeprefix('真希奈 · '), page.subtitle), *page.panels)


# --- drawing ----------------------------------------------------------------------------------------------------

CLOSERS, OPENERS = tuple('，。、？！：；）》」』…'), tuple('（《「『')


def _whole(lines):
    """Take one character along when a line would start with closing punctuation or end on an opening bracket."""
    for index in range(1, len(lines)):
        last, line = lines[index - 1], lines[index]
        while len(last) > 2 and (line.startswith(CLOSERS) or last.endswith(OPENERS)):
            last, line = last[:-1], last[-1] + line
        lines[index - 1:index + 1] = last, line
    return lines


def _balanced(c, text, size, weight, width):
    """Wrap, but never leave one or two characters alone on the last line."""
    lines = _whole(c.wrap(text, size, weight, width))
    if len(lines) > 1 and len(lines[-1].strip()) < 4:
        for less in range(20, 200, 20):
            tried = _whole(c.wrap(text, size, weight, width - less))
            if len(tried) > len(lines):
                break
            if len(tried[-1].strip()) >= 4:
                return tried
    return lines


def _write(c, x, y, text, size, color, weight='medium', width=ROOM, line=None):
    line = line or round(size * 1.5)
    for value in _balanced(c, text, size, weight, width):
        y += c.text(x, y, value, size, color, weight, line=line)
    return y


def _lane(c, x, y, width, beats, *, labels=False):
    """A strip of the drum lane: one note for every week or month, larger where more was recorded."""
    height = 116
    c.rect(x, y, width, height, LANE, 20)
    middle = y + height / 2
    c.rect(x + 20, middle - 1, width - 40, 2, '#2F6A60')
    step = (width - 40) / len(beats)
    years = {}
    for index, beat in enumerate(beats):
        cx = x + 20 + step * (index + .5)
        if beat.size:
            radius = min((17, 24, 31)[beat.size - 1], step / 2 - 2)
            c.circle(cx, middle, radius, '#FFF7E8')
            c.circle(cx, middle, radius * .8, CORAL)
        elif beat.ahead:
            c.circle(cx, middle, 9, LANE, '#5D9488', 2)
        else:
            c.circle(cx, middle, 6, '#5D9488')
        if labels:
            c.text(cx, y + height + 8, beat.label.removesuffix('月'), 26, MUTED, anchor='m', line=36)
            if beat.year:
                years.setdefault(beat.year, []).append(cx)
                if index and beats[index - 1].year != beat.year:
                    c.rect(cx - step / 2 - 1, y + 12, 2, height - 24, '#5D9488')
    if years:
        for year, centers in years.items():
            c.text((centers[0] + centers[-1]) / 2, y + height + 44, str(year), 26, TEAL, 'bold',
                   anchor='m', line=36)
        return y + height + 80
    return y + height + (44 if labels else 0)


def _figures(c, y, figures):
    """Up to three to a row; a short last row keeps full width."""
    rows = [figures[i:i + 3] for i in range(0, len(figures), 3)]
    if len(figures) == 4:
        rows = [figures[:2], figures[2:]]
    for row in rows:
        width = ROOM / len(row)
        for index, (label, value, unit) in enumerate(row):
            x = X + index * width
            c.text(x, y, label, 26, MUTED, line=38)
            c.text(x, y + 38, f'{value:,}', 54, TEAL, 'heavy', line=68)
            c.text(x + c.measure(f'{value:,}', 54, 'heavy') + 8, y + 46, unit, 26, MUTED, line=64)
        y += 126
    return y - 20


def _moments(c, y, rows, *, edge=None, inset=0):
    left, width = MARGIN + inset, INNER - 2 * inset
    x = left + 40
    for row in rows:
        mark, top = len(c.ops), y
        y += 28
        if row.number:
            used = c.pill(left + width - 32, y - 2, f'回忆卡 {row.number}', TEAL, MINT, h=44, size=28, right=True)
            if c.measure(row.date, 30) + used + 16 > width - 80:
                y += 48
        y = _write(c, x, y, row.date, 30, MUTED, width=width - 80, line=44) + 4
        y = _write(c, x, y, row.chart.name, 38, INK, 'heavy', width - 80, 52)
        y += c.text(x, y, parts.meta(row.chart), 28, MUTED, line=42) + 6
        for value in row.result.replace(' · 个人最佳', '\n个人最佳').splitlines():
            y = _write(c, x, y, value, 34, TEAL, 'bold', width - 80, 48)
        for value in filter(None, (row.detail, row.labels)):
            y = _write(c, x, y, value, 29, SAND_TEXT if value == row.labels else BODY, width=width - 80, line=43)
        y += 26
        c.ops.insert(mark, ('rect', left, top, left + width, y, 24, CARD, edge, 2 if edge else 0))
        c.ops.insert(mark + 1, ('rect', left + 14, top + 26, left + 20, y - 26, 3, CORAL, None, 0))
        y += 18
    return y - 18


def _strides(c, y, rows, x=X, width=ROOM):
    for row in rows:
        y = _write(c, x, y, row.chart.name, 36, INK, 'bold', width, 50)
        y = _write(c, x, y, parts.meta(row.chart, row.date), 29, MUTED, width=width, line=43) + 6
        before, after = f'{row.before:,}', f'{row.after:,}'
        c.text(x, y, before, 32, MUTED, 'bold', line=56)
        left = x + c.measure(before, 32, 'bold') + 18
        c.text(left, y, '→', 32, MUTED, line=56)
        left += c.measure('→', 32) + 18
        c.text(left, y, after + ' 分', 42, TEAL, 'heavy', line=56)
        c.pill(x + width, y + 5, f'+{row.after - row.before:,}', CORAL_INK, CORAL_TINT, h=46, size=27, weight='bold',
               right=True)
        y += 56 + 26
    return y - 26


def _seal(c, cx, cy, top, bottom, radius=84):
    """A postmark. Drawn only for a finished period."""
    c.circle(cx, cy, radius, None, CORAL, 4)
    c.circle(cx, cy, radius - 12, None, CORAL, 2)
    c.text(cx, cy - 38, top, 32, CORAL_INK, 'heavy', anchor='m', line=42)
    c.text(cx, cy + 4, bottom, 26, CORAL_INK, 'bold', anchor='m', line=36)


def _section(c, y, label):
    c.sparkle(MARGIN + 12, y + 24, 26, SAND)
    c.text(MARGIN + 36, y, label, 34, INK, 'bold', line=48)
    return y + 64


def _panel(c, y, draw):
    mark, top = len(c.ops), y
    y = draw(y + 36) + 36
    parts.card(c, mark, top, y, 28)
    return y


def _season_hero(c, d):
    mark = len(c.ops)
    parts.eyebrow(c, 40, 600, color=HERO_MUTED, name_color=CARD, rule=TEAL_SOFT)
    y = 96
    used = c.pill(MARGIN, y, d.name, INK, parts.GOLD, h=54, size=30, weight='bold', pad=24)
    c.pill(MARGIN + used + 14, y, d.status, HERO_TEXT, '#2F6A60', h=54, size=26)
    y += 74
    y = _write(c, MARGIN, y, d.theme, 64, CARD, 'heavy', 620, 84)
    y += c.text(MARGIN, y + 2, d.period, 29, HERO_TEXT, 'bold', line=44) + 2
    if d.reason:
        y = _write(c, MARGIN, y + 2, d.reason, 27, HERO_MUTED, width=620, line=41)
    y = max(y + 28, 372)
    lane = y
    y = _lane(c, MARGIN, y, INNER, d.beats) if d.beats else y
    y += 12 + c.text(MARGIN, y + 12, '一个鼓点是一周，越大练过的谱面越多', 26, HERO_MUTED, line=38) + 30
    front = c.ops[mark:]
    del c.ops[mark:]
    c.rect(0, 0, WIDTH, y, TEAL)
    center = (lane + 24) / 2 + 12
    c.circle(866, center, 196, None, '#2F6A60', 2)
    c.circle(866, center, 132, MINT)
    if parts.makina() is not None:
        c.image(778, center - 143, 176, 286, parts.makina())
    c.sparkle(716, center - 96, 26, parts.GOLD)
    c.sparkle(990, center + 74, 18, parts.GOLD)
    c.ops.extend(front)
    # The torn edge of a ticket.
    for index in range(27):
        c.circle(index * 40, y, 12, GROUND)
    return y + 40


def _season_words(c, y, d):
    mark, top = len(c.ops), y
    room = ROOM - (0 if d.running or d.empty else 200)
    y += 38
    y = _write(c, X, y, d.voice, 34, INK, 'bold', room, 52)
    y += 14 + c.text(X, y + 14, '真希奈', 28, TEAL, 'bold', line=42) + 34
    if room < ROOM:
        y = max(y, top + 220)
        _seal(c, RIGHT - 70, (top + y) / 2, d.name, d.end[2:])
    c.ops.insert(mark, ('rect', MARGIN, top, WIDTH - MARGIN, y, 28, MINT, None, 0))
    return y


def _season(c, d):
    y = _season_hero(c, d)
    if d.empty:
        y = _note(c, y, '', d.empty) + 28
    if d.figures or d.facts:
        def summary(top):
            if len(d.figures) and sum(value for label, value, _ in d.figures if label == '练习记录') > 3:
                top = _figures(c, top, d.figures)
                if d.facts:
                    c.rect(X, top + 8, ROOM, 2, RULE)
                    top += 28
            elif d.figures:
                left = X
                for label, value, unit in d.figures:
                    text = f'{label} {value} {unit}'
                    width = c.measure(text, 32, 'bold')
                    if left > X and left + width > RIGHT:
                        left, top = X, top + 52
                    c.text(left, top, text, 32, INK, 'bold', line=50)
                    left += width + 40
                top += 56
            for text in d.facts:
                top = _write(c, X, top, text, 28, BODY, line=44)
            return top
        y = _panel(c, y, summary) + 28
    if d.favorite:
        def regular(top):
            c.text(X, top, '这一章的常客', 27, SAND_TEXT, 'bold', line=40)
            top = _write(c, X, top + 46, d.favorite.chart.name, 42, INK, 'heavy', line=58)
            top += c.text(X, top, parts.meta(d.favorite.chart), 26, MUTED, line=40)
            return _write(c, X, top + 6, d.favorite.text, 29, BODY, line=44)
        y = _panel(c, y, regular) + 28
    if d.moments:
        y = _moments(c, _section(c, y, '值得回看的瞬间'), d.moments) + 32
    if d.strides:
        y = _section(c, y, '走得最远的一步')
        y = _panel(c, y, lambda top: _strides(c, top, d.strides)) + 28
    if d.habits:
        y = _section(c, y, '最近的节奏')
        y = _panel(c, y, lambda top: _write(c, X, top, d.habits[0], 29, BODY, line=44)) + 28
    y = _season_words(c, y, d)
    if d.revised:
        y += 16 + c.text(MARGIN, y + 16, d.revised, 26, MUTED, line=38)
    return y + MARGIN


def _stamp(c, x, y, name, date):
    """A postage stamp with its perforation, cancelled by the postmark."""
    w, h = 196, 236
    c.rect(x, y, w, h, CARD)
    for index in range(10):
        c.circle(x + 8 + index * 20, y, 6, PAPER)
        c.circle(x + 8 + index * 20, y + h, 6, PAPER)
    for index in range(12):
        c.circle(x, y + 8 + index * 20, 6, PAPER)
        c.circle(x + w, y + 8 + index * 20, 6, PAPER)
    c.rect(x + 16, y + 16, w - 32, h - 32, MINT)
    if parts.makina() is not None:
        c.image(x + 34, y + 20, 128, h - 36, parts.makina())
    _seal(c, x - 44, y + h - 40, name, date[2:], 80)


def _ruled(c, y, text, size=31, color=INK, weight='medium'):
    line = 58
    for value in _balanced(c, text, size, weight, ROOM):
        c.text(X, y, value, size, color, weight, line=line)
        c.rect(X, y + line - 3, ROOM, 2, PAPER_LINE)
        y += line
    return y


def _letter(c, d):
    top, mark = 28, len(c.ops)
    mine = len(c.ops)
    parts.eyebrow(c, 68, 500)
    # The brand line starts at the page margin; the letter has its own.
    c.ops[mine:] = [_moved(op, X - MARGIN, 0) for op in c.ops[mine:]]
    y = 122
    y += c.text(X, y, d.name, 78, INK, 'heavy', line=100)
    y += c.text(X, y, '写给一起练习的你', 36, TEAL, 'bold', line=54)
    y += c.text(X, y + 4, d.period, 27, MUTED, line=42)
    _stamp(c, WIDTH - MARGIN - 236, 68, d.name, d.date)
    y = max(y + 36, 372)
    y = _ruled(c, y, d.voice, 33, TEAL, 'bold')
    for text in (*d.opening, *d.body, *(() if d.shared else d.private)):
        y = _ruled(c, y, text)
    if d.beats:
        y += 44
        c.text(X, y, '每月的鼓点', 32, INK, 'bold', line=46)
        y = _lane(c, X, y + 58, ROOM, d.beats, labels=True)
        y += c.text(X, y + 4, '只统计能确定月份的练习。鼓点越大，记录越多。', 26, MUTED, line=38)
    if d.moments:
        y += 44
        c.text(X, y, '信里的练习片段', 34, INK, 'bold', line=46)
        y = _moments(c, y + 62, d.moments, edge=PAPER_LINE, inset=14)
    if d.strides:
        y += 44
        c.text(X, y, '这一年的最佳变化', 34, INK, 'bold', line=46)
        y = _strides(c, y + 62, d.strides)
    y += 40
    for text in d.closing:
        y = _ruled(c, y, text)
    y += 22
    c.text(RIGHT, y, '真希奈', 40, TEAL, 'heavy', anchor='r', line=56)
    c.text(RIGHT, y + 56, d.date, 26, MUTED, anchor='r', line=40)
    y += 96
    if d.revised:
        y += 12 + c.text(X, y + 12, d.revised, 26, MUTED, line=38)
    y += 44
    c.ops[mark:mark] = [('rect', 24, top, WIDTH - 24, y, 20, PAPER, PAPER_EDGE, 3)]
    return y + 28


def _essay(c, d):
    y = parts.header(c, f'{d.name}随笔', d.period) + 32
    mark, top = len(c.ops), y
    y = _write(c, X, y + 40, d.title, 46, INK, 'heavy', line=66) + 20
    for text in d.paragraphs:
        y = _write(c, X, y, text, 32, BODY, line=54) + 22
    c.text(RIGHT, y + 6, '真希奈', 32, TEAL, 'heavy', anchor='r', line=46)
    y += 92
    c.ops.insert(mark, ('rect', MARGIN, top, WIDTH - MARGIN, y, 28, PAPER, PAPER_EDGE, 3))
    return y + MARGIN


def season(c, screen):
    d = screen.feature
    if isinstance(d, Essay):
        return _essay(c, d)
    if isinstance(d, Season) and d.shared:
        return share_draw(c, 0, d)
    return _season(c, d) if isinstance(d, Season) else _notice(c, d)


def anniversary(c, screen):
    d = screen.feature
    if isinstance(d, Letter) and d.shared:
        return share_draw(c, 0, d)
    if isinstance(d, Letter):
        return _letter(c, d)
    if isinstance(d, Beginning):
        y = parts.header(c, d.title) + 28
        y = parts.bubble(c, y, d.text) + 32
        if d.first:
            y = _moments(c, _section(c, y, '最早的练习记录'), (d.first,)) + 28
        return _write(c, MARGIN, y, d.note, 29, BODY, width=INNER) + MARGIN
    return _notice(c, d)


def _note(c, y, title, body):
    def draw(top):
        if title:
            top = _write(c, X, top, title, 36, INK, 'bold', line=52) + (8 if body else 0)
        return _write(c, X, top, body, 30, BODY, line=46) if body else top
    return _panel(c, y, draw)


def _notice(c, d):
    return _note(c, parts.header(c, d.title) + 32, d.lead, d.body) + MARGIN


def _habit_rows(c, y, lines):
    for text, basis in lines:
        y = _write(c, X, y, text, 30, INK, 'bold', line=46)
        y += c.text(X, y, '依据 ' + basis, 26, MUTED, line=40) + 14
    return y - 14


def _pair(c, y, row):
    def draw(y):
        y = _write(c, X, y, row.chart.name, 38, INK, 'heavy', line=52)
        y += c.text(X, y, parts.meta(row.chart), 26, MUTED, line=40) + 16
        half = ROOM / 2
        for x, label, date, score, color in ((X, '开始记录', row.since, row.before, MUTED),
                                             (X + half, '现在', row.until, row.after, TEAL)):
            c.text(x, y, f'{label} · {date}', 26, MUTED, line=38)
            c.text(x, y + 40, f'{score:,} 分', 44, color, 'heavy', line=62)
        y += 114
        # The bar spans the full million, so two rows can be compared with each other.
        c.bar(X, y, ROOM, row.after / 1_000_000, CORAL if row.after > row.before else TEAL_SOFT, h=14)
        c.bar(X, y, ROOM * min(1, row.before / 1_000_000), 1, TEAL_SOFT, h=14)
        y += 30
        chips = ([f'+{row.after - row.before:,} 分'] if row.after > row.before else []) + list(row.changes)
        left = X
        for index, text in enumerate(chips):
            colors = (CORAL_INK, CORAL_TINT) if index == 0 and row.after > row.before else (TEAL, MINT)
            width = c.measure(text, 26, 'bold') + 36
            if left > X and left + width > RIGHT:
                left, y = X, y + 58
            left += c.pill(left, y, text, *colors, h=46, size=26, weight='bold', pad=18) + 12
        return y + 46
    return _panel(c, y, draw)


def compare(c, screen):
    d = screen.feature
    y = parts.header(c, '成长对照', d.heading) + 28
    if d.voice:
        y = parts.bubble(c, y, d.voice) + 28
    if d.sheet:
        mark, top = len(c.ops), y
        y = _write(c, X, y + 24, d.sheet, 28, SAND_TEXT, 'bold', line=43) + 24
        c.ops.insert(mark, ('rect', MARGIN, top, WIDTH - MARGIN, y, 24, SAND_TINT, None, 0))
        y += 24
    for row in d.rows:
        y = _pair(c, y, row) + 24
    if not d.rows:
        y = _note(c, y, *d.empty) + 24
    if d.habits:
        y = _section(c, y + 8, '最近的节奏')
        y = _panel(c, y, lambda top: _write(c, X, _habit_rows(c, top, d.habits) + 18, HABIT_NOTE, 26, MUTED, line=40)) + 24
    return y - 24 + MARGIN


def habit_setting(c, screen):
    d = screen.feature
    y = _note(c, parts.header(c, '习惯提示') + 32, d.lead, d.body)
    if d.lines:
        y = _panel(c, y + 24, lambda top: _habit_rows(c, top, d.lines))
    return y + MARGIN


def _moved(op, dx, dy):
    kind = op[0]
    if kind in ('rect', 'ellipse'):
        return kind, op[1] + dx, op[2] + dy, op[3] + dx, op[4] + dy, *op[5:]
    if kind in ('polygon', 'stroke'):
        return kind, tuple((x + dx, y + dy) for x, y in op[1]), *op[2:]
    return kind, op[1] + dx, op[2] + dy, *op[3:]


def share_draw(c, y, card):
    """The page itself without a name on it, placed where the common share page asks for it."""
    ops, c.ops = c.ops, []
    player, c.player = c.player, ''
    try:
        bottom = _season(c, card) if isinstance(card, Season) else _letter(c, card)
        c.ops = ops + [_moved(op, 0, y) for op in c.ops]
    finally:
        c.player = player
    return y + bottom
