"""Render four compact module panels on a phone-width, single-frame PNG."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from taiko_bot.runtime.player.center.recommendation_support.font_fallback import draw_text, font_runs
from taiko_bot.runtime.player.center.recommendation_support.paths import ROOT
from .batch_selection import DISPLAY_LIMIT
from .bot import LABELS

WIDTH, SIDE, GUTTER, PAD = 800, 14, 12, 12
PANEL_WIDTH = (WIDTH - 2 * SIDE - GUTTER) // 2
INK, MUTED = '#172D39', '#415560'
PAPER, RULE = '#FFFFFF', '#D6DEDF'
MODULE_COLORS = {
    'pb': ('#9D352D', '#FCE9E4'),
    'flag': ('#715099', '#F1EAF8'),
    'specialist': ('#086660', '#DFF3EE'),
    'crown': ('#85550B', '#FFF0D3'),
}


@lru_cache(maxsize=12)
def _font(size, bold=False):
    weight = 'Bold' if bold else 'Regular'
    fonts = ((Path(f'/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc'), 2),
             (ROOT / 'assets/fonts/DDFont.ttf', 0),
             (Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'), 0))
    for path, index in fonts:
        if path.is_file():
            return ImageFont.truetype(str(path), size, index=index)
    raise OSError('Chinese recommendation font unavailable')


def _width(text, font):
    return sum(f.getlength(run) for run, f in font_runs(text, font))


def _title(text, font, width):
    if _width(text, font) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _width(text[:mid].rstrip() + '…', font) <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + '…'


def _panel(draw, section, x, y, row_height):
    color, tint = MODULE_COLORS[section.module]
    right = x + PANEL_WIDTH
    header = 52
    bottom = y + header + DISPLAY_LIMIT * row_height
    draw.rounded_rectangle((x, y, right, bottom), radius=13, fill=PAPER, outline=RULE, width=2)
    draw.rounded_rectangle((x, y, right, y + header), radius=13, fill=tint)
    draw.rectangle((x, y + header - 14, right, y + header), fill=tint)
    draw_text(draw, (x + PAD, y + 3), LABELS[section.module], _font(32, True), color)
    count = f'{len(section.cards)} 首'
    if len(section.cards) < DISPLAY_LIMIT:
        count += f' · 缺 {DISPLAY_LIMIT - len(section.cards)}'
    draw_text(draw, (right - PAD - _width(count, _font(23)), y + 10), count, _font(23), color)

    for index, card in enumerate(section.cards):
        top = y + header + index * row_height
        left = x + PAD
        if index:
            draw.line((left, top, right - PAD, top), fill=RULE, width=1)
        badge = f'{card.difficulty}★{card.stars}'
        badge_width = _width(badge, _font(23))
        draw_text(draw, (right - PAD - badge_width, top + 8), badge, _font(23), color)
        title_width = PANEL_WIDTH - 2 * PAD - badge_width - 8
        title_font = next((_font(n, True) for n in (28, 26, 24)
                           if _width(card.title, _font(n, True)) <= title_width), _font(24, True))
        draw_text(draw, (left, top + 3), _title(card.title, title_font, title_width), title_font, INK)
        for line_index, line in enumerate(card.lines):
            size = 25
            while size > 1 and _width(line, _font(size)) > PANEL_WIDTH - 2 * PAD:
                size -= 1
            draw_text(draw, (left, top + 42 + line_index * 33), line, _font(size),
                      MUTED if line_index else INK)
    return bottom


def render_image(sheet):
    row_heights = (113, 81)
    header = 78
    height = header + sum(52 + DISPLAY_LIMIT * h for h in row_heights) + GUTTER + 60
    with Image.new('RGB', (WIDTH, height), '#F2F5F4') as image:
        draw = ImageDraw.Draw(image)
        draw_text(draw, (SIDE, 6), '推荐歌曲', _font(43, True), INK)
        total = f'{len(sheet.action_ids)} 首'
        draw_text(draw, (WIDTH - SIDE - _width(total, _font(28)), 25), total, _font(28), MUTED)
        y = header
        for row, row_height in enumerate(row_heights):
            for col in range(2):
                start_x = SIDE + col * (PANEL_WIDTH + GUTTER)
                bottom = _panel(draw, sheet.sections[row * 2 + col], start_x, y, row_height)
            y = bottom + GUTTER
        draw_text(draw, (SIDE, y + 1), '换歌请发送「推荐歌曲 换一批」', _font(25), MUTED)
        with BytesIO() as data:
            image.save(data, format='PNG')
            return data.getvalue()
