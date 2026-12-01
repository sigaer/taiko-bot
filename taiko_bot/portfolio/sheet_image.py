"""Render four compact module panels on a phone-width, single-frame PNG."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from taiko_application.dani.common import BLACK, CARD_FILL, CARD_STROKE, TEXT_MAIN, TEXT_SUB, WHITE
from taiko_bot.runtime.player.center.recommendation_support.font_fallback import draw_text, font_runs, text_bbox
from taiko_bot.runtime.player.center.recommendation_support.paths import ROOT
from .batch_selection import DISPLAY_LIMIT
from .bot import LABELS

WIDTH, SIDE, GUTTER, PAD = 800, 18, 14, 13
PANEL_WIDTH = (WIDTH - 2 * SIDE - GUTTER) // 2
PANEL_HEADER = 45
MODULE_LABELS = {**LABELS, 'pb': '刷分'}
MODULE_COLORS = {'pb': '#FF796B', 'flag': '#B390ED', 'specialist': '#4DCEB3', 'crown': '#FFD054'}
PANEL_FILL = (*CARD_FILL[:3], 245)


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


def _fit_title(draw, text, width):
    for size in range(28, 21, -1):
        font = _font(size, True)
        if text_bbox(draw, text, font)[2] <= width:
            return text, font
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_bbox(draw, text[:mid].rstrip() + '…', font)[2] <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + '…', font


def _centered(draw, cx, cy, label, font, fill, stroke, *, white_outline=False):
    top, bottom = font.getbbox(label)[1::2]
    pos = (cx - _width(label, font) / 2, cy - (top + bottom) / 2)
    if white_outline:
        draw_text(draw, pos, label, font, fill, stroke_width=stroke + 2, stroke_fill=WHITE)
    draw_text(draw, pos, label, font, fill, stroke_width=stroke, stroke_fill=BLACK)


def _panel(draw, section, x, y, row_height, label_font):
    right = x + PANEL_WIDTH
    bottom = y + PANEL_HEADER + DISPLAY_LIMIT * row_height
    # Match the rounded cream song frame, brown edge and offset shadow of Dani progress.
    draw.rounded_rectangle((x + 5, y + 6, right + 5, bottom + 6), radius=18, fill=(0, 0, 0, 44))
    draw.rounded_rectangle((x, y, right, bottom), radius=18, fill=PANEL_FILL, outline=CARD_STROKE, width=3)
    _centered(draw, (x + right) / 2, y + PANEL_HEADER / 2, MODULE_LABELS[section.module], label_font,
              MODULE_COLORS[section.module], 2, white_outline=True)
    if len(section.cards) < DISPLAY_LIMIT:
        note = '候选不足'
        draw_text(draw, (right - PAD - _width(note, _font(20)), y + 13), note, _font(20), TEXT_SUB)

    for index, card in enumerate(section.cards):
        top = y + PANEL_HEADER + index * row_height
        left = x + PAD
        if index:
            draw.line((left, top, right - PAD, top), fill=(98, 63, 37, 46), width=1)
        badge = f'{card.difficulty}★{card.stars}'
        badge_font = _font(23)
        badge_left, _, badge_right, _ = text_bbox(draw, badge, badge_font)
        badge_x = right - PAD - badge_right
        draw_text(draw, (badge_x, top + 8), badge, badge_font, TEXT_SUB)
        title, title_font = _fit_title(draw, card.title, badge_x + badge_left - 8 - left)
        draw_text(draw, (left, top + 3), title, title_font, TEXT_MAIN)
        for line_index, line in enumerate(card.lines):
            size = 25
            while size > 1 and _width(line, _font(size)) > PANEL_WIDTH - 2 * PAD:
                size -= 1
            draw_text(draw, (left, top + 44 + line_index * 35), line, _font(size),
                      TEXT_SUB if line_index else TEXT_MAIN)
    return bottom


def render_image(sheet, *, assets=None):
    assets = ROOT / 'assets' if assets is None else assets
    row_heights = (120, 86)
    header = 78
    height = header + sum(PANEL_HEADER + DISPLAY_LIMIT * h for h in row_heights) + GUTTER + 50
    with Image.open(assets / 'templates/dani_up.png') as source:
        background = source.convert('RGB')
    with background, ImageOps.fit(background, (WIDTH, height), method=Image.Resampling.LANCZOS) as image:
        draw = ImageDraw.Draw(image, 'RGBA')
        font_path = str(assets / 'fonts/FZPW_GBK.ttf')
        _centered(draw, WIDTH / 2, header / 2 + 5, '推荐歌曲',
                  ImageFont.truetype(font_path, 45), WHITE, 4)
        label_font = ImageFont.truetype(font_path, 31)
        y = header
        for row, row_height in enumerate(row_heights):
            for col in range(2):
                start_x = SIDE + col * (PANEL_WIDTH + GUTTER)
                bottom = _panel(draw, sheet.sections[row * 2 + col], start_x, y, row_height, label_font)
            y = bottom + GUTTER
        _centered(draw, WIDTH / 2, height - 22, '换歌请发送「推荐歌曲 换一批」', _font(25), WHITE, 2)
        with BytesIO() as data:
            image.save(data, format='PNG')
            return data.getvalue()
