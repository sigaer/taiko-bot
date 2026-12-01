"""Render the complete public sheet as a single, vertically scrollable PNG."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from taiko_bot.runtime.player.center.recommendation_support.font_fallback import draw_text, font_runs
from taiko_bot.runtime.player.center.recommendation_support.paths import ROOT
from .bot import LABELS

WIDTH, SIDE = 768, 28
INK, MUTED = '#192D39', '#435762'
PAPER, RULE = '#FFFEFB', '#DBDEDC'
HEADER = '#233943'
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


def _wrap(text, font, width):
    """Keep words together where possible and allow long mixed-script titles to wrap."""
    lines = []
    while text and _width(text, font) > width:
        lo, hi = 1, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _width(text[:mid], font) <= width:
                lo = mid
            else:
                hi = mid - 1
        end = lo
        if text[end-1].isascii() and text[end].isascii() and not text[end].isspace():
            space = text.rfind(' ', 0, end)
            if space > 0:
                end = space
        lines.append(text[:end].rstrip())
        text = text[end:].lstrip()
    if text:
        lines.append(text)
    return lines


def _lines(draw, x, y, lines, font, color, step):
    for line in lines:
        draw_text(draw, (x, y), line, font, color)
        y += step
    return y


def _panel(height, background):
    panel = Image.new('RGB', (WIDTH, height), background)
    return panel, ImageDraw.Draw(panel)


def _header(sheet):
    small, number = _font(25), _font(32, True)
    shortage = '、'.join(f'{LABELS[m]} 缺 {n} 项' for m, n in sheet.shortfalls.items() if n)
    warnings = _wrap('候选不足 · ' + shortage, small, WIDTH - 2*SIDE) if shortage else []
    panel, draw = _panel(172 + 36 * len(warnings), HEADER)
    draw.rectangle((0, 0, WIDTH, 6), fill='#D85B46')
    draw_text(draw, (SIDE, 12), '推荐歌曲', _font(45, True), 'white')
    total = f'{len(sheet.cards)} 张谱面'
    draw_text(draw, (WIDTH-SIDE-_width(total, small), 39), total, small, '#E2EBE9')
    gap = (WIDTH-2*SIDE) // 4
    for i, (module, count) in enumerate(sheet.counts.items()):
        x = SIDE + i*gap
        draw.line((x, 91, x+gap-16, 91), fill='#71878D', width=2)
        label = LABELS[module]
        draw_text(draw, (x, 111), label, small, '#E2EBE9')
        draw_text(draw, (x+_width(label, small)+12, 102), str(count), number, 'white')
    _lines(draw, SIDE, 156, warnings, small, '#FFDCA8', 36)
    return panel


def _card(card):
    title_font, badge_font, body, detail = _font(32, True), _font(24, True), _font(27), _font(24)
    badge = f'{card.difficulty} ★{card.stars}'
    badge_width = int(_width(badge, badge_font)) + 25
    title_lines = _wrap(card.title, title_font, WIDTH - 2*SIDE - badge_width - 20)
    title_height = max(1, len(title_lines)) * 43
    content_x = SIDE + 108
    text_width = WIDTH - SIDE - content_x
    entries = [(_wrap(f'{goal.status}  →  {goal.goal}', body, text_width),
                _wrap(goal.progress, detail, text_width), goal.module) for goal in card.goals]
    height = 18 + title_height + 6 + sum(len(t)*39 + len(p)*33 + 9 for t, p, _ in entries) + 10
    panel, draw = _panel(height, PAPER)
    _lines(draw, SIDE, 15, title_lines, title_font, INK, 43)
    badge_x = WIDTH - SIDE - badge_width
    draw.rounded_rectangle((badge_x, 20, WIDTH-SIDE, 56), radius=8, fill='#EDF0EF')
    draw_text(draw, (badge_x+12, 17), badge, badge_font, MUTED)
    y = 18 + title_height + 6
    for lines, progress, module in entries:
        color, tint = MODULE_COLORS[module]
        label = LABELS[module]
        label_width = _width(label, badge_font)
        draw.rounded_rectangle((SIDE, y+3, content_x-15, y+36), radius=7, fill=tint)
        draw_text(draw, (SIDE+(content_x-SIDE-15-label_width)/2, y-1), label, badge_font, color)
        y = _lines(draw, content_x, y-2, lines, body, INK, 39) + 2
        y = _lines(draw, content_x, y, progress, detail, MUTED, 33) + 9
    draw.line((SIDE, height-1, WIDTH-SIDE, height-1), fill=RULE, width=2)
    return panel


def render_image(sheet):
    panels = [_header(sheet), *(_card(card) for card in sheet.cards)]
    footer, draw = _panel(72, '#F1F1EB')
    draw_text(draw, (SIDE, 18), '「推荐歌曲 换一批」    「推荐歌曲 刷新」', _font(24), INK)
    panels.append(footer)
    with Image.new('RGB', (WIDTH, sum(panel.height for panel in panels))) as image:
        y = 0
        for panel in panels:
            image.paste(panel, (0, y))
            y += panel.height
            panel.close()
        with BytesIO() as data:
            image.save(data, format='PNG')
            return data.getvalue()
