"""Building blocks shared by every Makina picture layout."""
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from PIL import Image

from . import copy
from .canvas import (BODY, CARD, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, RULE, SAND, SAND_INK, SAND_TINT, TEAL,
                     TRACK, WIDTH)

WHITE = '#FFFFFF'
GOLD = '#F2C766'
EYEBROW = 'MY MAKINA'
# nameplate fill, name colour, sparkle colour
_PLATES = {'owned': (TEAL, WHITE, GOLD), 'open': (MINT, TEAL, TEAL), 'locked': (NEUTRAL, BODY, '#7C918A')}


@lru_cache(maxsize=1)
def _portrait(path, revision):
    with Image.open(path) as image:
        return image.convert('RGBA')


def makina():
    path = Path(__file__).with_name('assets') / 'makina.png'
    try:
        stat = path.stat()
        return _portrait(path, (stat.st_dev, stat.st_ino, stat.st_ctime_ns))
    except OSError:
        return None


def card(c, mark, top, bottom, radius=28, left=MARGIN, fill=CARD):
    """Put a card behind everything drawn since mark."""
    c.ops.insert(mark, ('rect', left, top, WIDTH - MARGIN, bottom, radius, fill, None, 0))


def eyebrow(c, y, width, line=34, color=TEAL, name_color=INK, rule=RULE):
    """The 'MY MAKINA' top line, followed by the player's name when known.

    Several players use Makina in one chat, so every picture names whose it is.
    width is the room from the left margin the line may use.
    """
    c.spaced(MARGIN, y, EYEBROW, 26, color, line=line)
    if not c.player:
        return
    x = MARGIN + sum(c.measure(char, 26, 'bold') + 5 for char in EYEBROW) + 11
    room = MARGIN + width - (x + 18)
    if room < 80:
        return
    c.rect(x, y + line / 2 - 11, 2, 22, rule, 1)
    c.text(x + 18, y, c.wrap(c.player, 26, 'bold', room, 1)[0], 26, name_color, 'bold', line=line)


def header(c, title, subtitle='', label='', value='', unit='', icon=False):
    y = MARGIN
    reserved = 0
    if value:
        unit_width = c.measure(unit, 30) + 8 if unit else 0
        value_width = c.measure(value, 56, 'heavy')
        reserved = max(value_width + unit_width + (56 if icon else 0), c.measure(label, 26)) + 32
    eyebrow(c, y, INNER - reserved)
    y += 34
    if value:
        c.text(WIDTH - MARGIN, y + 12, label, 26, MUTED, anchor='r', line=36)
        c.text(WIDTH - MARGIN - unit_width, y + 48, value, 56, INK, 'heavy', anchor='r', line=64)
        if unit:
            c.text(WIDTH - MARGIN, y + 56, unit, 30, MUTED, anchor='r', line=64)
        if icon:
            c.sparkle(WIDTH - MARGIN - unit_width - value_width - 34, y + 82, 44)
    for line in c.wrap(title, 60, 'heavy', INNER - reserved, 2):
        y += c.text(MARGIN, y, line, 60, INK, 'heavy', line=76)
    if subtitle:
        y += c.paragraph(MARGIN, y, subtitle, 28, MUTED, width=INNER - reserved, line=40)
    return y


def crumb(c, text):
    """The compact top line of a single-card page; returns the y below it."""
    eyebrow(c, MARGIN, INNER - c.measure(text, 26) - 32, line=38)
    c.text(WIDTH - MARGIN, MARGIN, text, 26, MUTED, anchor='r', line=38)
    return MARGIN + 58


def status(c, right, y, value, h=48):
    if value == copy.STATUS['completed']:
        return c.pill(right, y, value, TEAL, TRACK, h=h, right=True, icon='check')
    if value == copy.STATUS['accepted']:
        return c.pill(right, y, value, WHITE, TEAL, h=h, right=True, weight='bold')
    return c.pill(right, y, value, BODY, NEUTRAL, h=h, right=True)


def meta(chart, *extra):
    return ' · '.join(filter(None, (chart.difficulty, f'{chart.stars}★' if chart.stars else '', *extra)))


def footer(c, y, text=''):
    if not text:
        return y + MARGIN
    c.text(WIDTH / 2, y + 40, text, 26, MUTED, anchor='m', line=40)
    return y + 80 + MARGIN


def section(c, y, label, count='', dot=None):
    x = MARGIN
    if dot:
        c.circle(MARGIN + 10, y + 24, 10, dot)
        x += 36
    c.text(x, y, label, 34, INK, 'bold', line=48)
    x += c.measure(label, 34, 'bold') + 16
    if count:
        c.text(x, y, count, 26, MUTED, line=48)
        x += c.measure(count, 26) + 16
    c.rect(x, y + 23, WIDTH - MARGIN - x, 2, RULE)
    return y + 48


def note(c, y, title, body=''):
    """A plain card for an empty or closing state."""
    mark, top = len(c.ops), y
    y += 40
    if title:
        y += c.paragraph(MARGIN + 40, y, title, 36, INK, 'bold', INNER - 80, line=50)
    if body:
        y += 8 if title else 0
        y += c.paragraph(MARGIN + 40, y, body, 30, BODY, width=INNER - 80, line=46)
    y += 40
    card(c, mark, top, y)
    return y


def stages(c, x, y, inner, week):
    """The weekly stage bars and their names."""
    names = copy.STAGES[:week.available_stages]
    if not names:
        c.bar(x, y, inner, week.growth / 100)
        return y + 30 + c.paragraph(x, y + 30, copy.WEEK_PENDING, 26, MUTED, width=inner, line=38)
    count = len(copy.STAGES)
    step, width = 100 / count, (inner - 8 * (count - 1)) / count
    for index in range(count):
        sx = x + index * (width + 8)
        c.bar(sx, y, width, (week.growth - index * step) / step)
        if index < len(names):
            reached = index < week.stage
            c.text(sx, y + 30, names[index], 26, TEAL if reached else MUTED, 'bold' if reached else 'medium', line=36)
    return y + 66


def bubble(c, y, text):
    """Makina's line beside her portrait; returns the bottom."""
    left, width = MARGIN + 136, INNER - 136
    lines = c.wrap(text, 30, 'medium', width - 64)
    height = max(112, len(lines) * 46 + 56)
    c.rect(left, y, width, height, MINT, 28)
    for index, line in enumerate(lines):
        c.text(left + 32, y + (height - len(lines) * 46) / 2 + index * 46, line, 30, INK, line=46)
    c.circle(MARGIN + 56, y + height / 2, 56, WHITE)
    if makina() is not None:
        c.image(MARGIN, y + height / 2 - 56, 112, 112, makina(), crop=(44, 6, 156, 118), circle=True)
    return y + height


def plate(c, x, y, w, h, name, style='open', size=36):
    """A title's nameplate: the name between two sparkles."""
    fill, ink, star = _PLATES[style]
    c.rect(x, y, w, h, fill, 20)
    while size > 28 and c.measure(name, size, 'bold') > w - 112:
        size -= 2
    label = c.wrap(name, size, 'bold', w - 112, 1)[0]
    half, mark = c.measure(label, size, 'bold') / 2, round(size * 0.6)
    c.text(x + w / 2, y, label, size, ink, 'bold', anchor='m', line=h)
    for cx in (x + w / 2 - half - 16 - mark / 2, x + w / 2 + half + 16 + mark / 2):
        c.sparkle(cx, y + h / 2, mark, star)


def gains(c, x, y, width, values):
    """Reward chips that wrap within width; returns the bottom."""
    left = x
    for label, value in values:
        text = f'{label} +{value}'
        icon = 'sparkle' if label == '星砂' else None
        need = c.measure(text, 26, 'bold') + 40 + (32 if icon else 0)
        if left > x and left + need > x + width:
            left, y = x, y + 60
        left += c.pill(left, y, text, SAND_INK, SAND_TINT, weight='bold', icon=icon) + 12
    return y + 48


def tiles(c, y, values, height=190):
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


def timeline(c, y, rows, body):
    """Cards grouped under their date. body(c, x, y, width, row) draws one card's content and returns its bottom."""
    x = MARGIN + 144
    for date, group in groupby(rows, key=lambda row: row.date):
        top = y
        c.text(MARGIN, y, date, 32, TEAL, 'bold', line=44)
        count = 0
        for row in group:
            count += 1
            mark, start = len(c.ops), y
            y = body(c, x + 32, y + 28, WIDTH - MARGIN - x - 64, row) + 28
            card(c, mark, start, y, left=x)
            y += 16
        y -= 16
        if count > 1:
            c.rect(MARGIN + 6, top + 56, 4, y - top - 56, '#C9D8D1', 2)
        y += 32
    return y - 32


def sand(c, x, y, value, size=44, color=INK):
    """A star-sand amount with its sparkle; y is the top of the line. Returns the width."""
    mark = round(size * 0.72)
    c.sparkle(x + mark / 2, y + size * 0.64, mark, SAND)
    c.text(x + mark + 10, y, str(value), size, color, 'heavy', line=round(size * 1.28))
    return mark + 10 + c.measure(str(value), size, 'heavy')
