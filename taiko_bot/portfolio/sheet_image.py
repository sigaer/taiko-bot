"""Render the four recommendation modules as one phone-width song list.

Each module is a banner cut from the game's genre pattern followed by one row
per song. A row reads left to right: difficulty tag, title over its song ID,
then the goal drawn with the game's own score badges and crowns where the card
line names them. Goals achieved since the previous sheet lead their module as
shorter stamped rows; an open goal that has advanced carries a green marker.
"""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

from taiko_application.dani.common import BLACK, TEXT_MAIN, TEXT_SUB, WHITE
from taiko_bot.runtime.player.center.recommendation_support.font_fallback import draw_text, font_runs, text_bbox
from taiko_bot.runtime.player.center.recommendation_support.paths import ROOT
from .batch_selection import DISPLAY_LIMIT
from .bot import LABELS
from .inputs import stamp
from taiko_bot.runtime.request_timing import phase

WIDTH, MARGIN, PAD = 1080, 40, 36
HEADER, BAND, ROW, DONE_ROW, GAP, FOOTER = 150, 92, 116, 84, 52, 140
INSET = 10  # air between a banner or the panel edge and its first or last row
PANEL_WIDTH = WIDTH - 2 * MARGIN
RADIUS, EDGE = 30, 5
TAG_WIDTH, TITLE_GAP = 130, 22
PAGE, PAPER = (255, 241, 196), (255, 253, 248)
RULE = (*TEXT_MAIN, 30)
ADVANCE = '#2B9A58'
REWARD = '#F2B211'
REWARDED = '奖励已发放'
REWARD_NOTE = '此成绩版本已有 {} 张谱面获得真希奈奖励'

MODULE_LABELS = {**LABELS, 'pb': '刷分'}
MODULE_NOTES = {'pb': '刷新自己的最高分', 'flag': '再升一档成绩徽章', 'specialist': '针对一项能力练习', 'crown': '拿下更高一级皇冠'}
MODULE_TILES = {'pb': 'anime-bg', 'flag': 'gamemusic-bg', 'specialist': 'pop-bg', 'crown': 'classic-bg'}
MODULE_COLORS = {'pb': '#E8421A', 'flag': '#8A3FD1', 'specialist': '#1479C9', 'crown': '#B07A00'}
COURSE_COLORS = {'简单': '#F0502A', '普通': '#6FA51B', '困难': '#2B86AC', '鬼': '#E0338F', '里': '#6C3BDC'}
COURSE_ICONS = {name: f'diff/{index}' for index, name in enumerate(COURSE_COLORS, start=1)}
# best_score_rank 2..8, spelled as the recommendation modules and players write them.
BADGE_ICONS = {name: f'rank/{rank}' for rank, names in enumerate(
    (('白粹', '白粋'), ('铜粹', '铜粋'), ('银粹', '银粋'), ('金雅',), ('粉雅',), ('紫雅',), ('极', '極')), start=2)
    for name in names}
CROWN_ICONS = {'未通关': None, '已通关': 'crown/clear', '通关': 'crown/clear', '已全连': 'crown/full',
               '全连': 'crown/full', '已全良': 'crown/dondaful', '全良': 'crown/dondaful'}
STATE_ICONS = {'flag': BADGE_ICONS, 'crown': CROWN_ICONS}


def _file_version(path):
    try:
        return stamp(path)
    except FileNotFoundError:
        return None


@lru_cache(maxsize=24)
def _load_font(path, size, index, version):
    font = ImageFont.truetype(str(path), size, index=index)
    font.taiko_file_version = version
    return font


def _font(size, bold=False):
    weight = 'Bold' if bold else 'Regular'
    fonts = ((Path(f'/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc'), 2),
             (ROOT / 'assets/fonts/DDFont.ttf', 0),
             (Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'), 0))
    for path, index in fonts:
        version = _file_version(path)
        if version:
            return _load_font(path, size, index, version)
    raise OSError('Chinese recommendation font unavailable')


def _icon(path, size, ghost=False, trim=False):
    return _load_icon(path, size, ghost, trim, _file_version(path))


@lru_cache(maxsize=64)
def _load_icon(path, size, ghost, trim, version):
    """Fit an icon in a square. A missing one returns None so the row falls back to its text."""
    try:
        with Image.open(path) as source:
            icon = source.convert('RGBA')
    except OSError:
        return None
    if trim:  # the stamp sits in a wide transparent margin
        icon = icon.crop(icon.getbbox())
    scale = size / max(icon.size)
    icon = icon.resize((max(1, round(icon.width * scale)), max(1, round(icon.height * scale))),
                       Image.Resampling.LANCZOS)
    if ghost:  # the crown that has not been earned yet
        alpha = icon.getchannel('A').point(lambda value: value * 2 // 5)
        icon = icon.convert('LA').convert('RGBA')
        icon.putalpha(alpha)
    return icon


def _width(text, font):
    return sum(f.getlength(run) for run, f in font_runs(text, font))


def _write(draw, x, cy, text, font, fill, *, align='left', stroke=0, stroke_fill=BLACK, box='国'):
    """Centre every run on one reference glyph so mixed-script titles share a line."""
    top, bottom = font.getbbox(box)[1::2]
    width = _width(text, font)
    x -= {'left': 0, 'centre': width / 2, 'right': width}[align]
    draw_text(draw, (x, cy - (top + bottom) / 2), text, font, fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return width


def _fit(draw, text, width, sizes, bold=True):
    for size in sizes:
        font = _font(size, bold)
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


def _round(image, box, radius, fill, *, alpha=255, scale=3):
    """Paste an antialiased rounded shape; `fill` is a colour or an image of the box size."""
    left, top, right, bottom = map(round, box)
    size = right - left, bottom - top
    mask = Image.new('L', (size[0] * scale, size[1] * scale))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * scale, fill=alpha)
    image.paste(fill, (left, top), mask.reduce(scale))


def _pattern(assets, name, size, colour):
    path = assets / f'templates/{name}.png'
    return _load_pattern(path, size, colour, _file_version(path))


@lru_cache(maxsize=8)
def _load_pattern(path, size, colour, version):
    """The top of a genre tile at panel width. The flat module colour stands in if it is absent."""
    try:
        with Image.open(path) as source:
            tile = source.convert('RGB')
    except OSError:
        return Image.new('RGB', size, colour)
    tile = tile.resize((size[0], round(tile.height * size[0] / tile.width)), Image.Resampling.LANCZOS)
    return tile.crop((0, 0, *size))


def _tag(image, draw, assets, x, cy, card):
    """Difficulty tag: the course face over a bar in the course colour carrying the stars."""
    colour = COURSE_COLORS.get(card.difficulty, TEXT_SUB)
    icon = _icon(assets / f'icons/{COURSE_ICONS.get(card.difficulty)}.png', 60)
    label = f'★{card.stars}' if icon else f'{card.difficulty}★{card.stars}'
    left = x + (26 if icon else 0)
    _round(image, (left, cy - 23, x + TAG_WIDTH, cy + 23), 23, BLACK)
    _round(image, (left + 3, cy - 20, x + TAG_WIDTH - 3, cy + 20), 20, colour)
    text_left = x + 56 if icon else left
    _write(draw, (text_left + x + TAG_WIDTH - 6) / 2, cy, label, _font(25, True), WHITE, align='centre', box='0')
    if icon:
        image.paste(icon, (x + (60 - icon.width) // 2, cy - icon.height // 2), icon)


def _step(image, draw, right, cy, before, after):
    """Earned state, a small arrowhead, then the larger state to earn."""
    x = right - after.width
    image.paste(after, (x, cy - after.height // 2), after)
    x -= 34
    draw.polygon(((x + 8, cy - 11), (x + 22, cy), (x + 8, cy + 11)), fill=(*TEXT_MAIN, 110))
    x -= before.width + 4
    image.paste(before, (x, cy - before.height // 2), before)
    return x


def _state(assets, module, name, size, ghost=False):
    names = STATE_ICONS.get(module, {})
    if name not in names:
        return None
    # Trimmed, so badges and crowns end on the same right edge as the score and chip goals.
    return _icon(assets / f'icons/{names[name] or "crown/clear"}.png', size, ghost and names[name] is None, True)


def _chip(image, draw, centre, cy, text, colour, size, height):
    font = _font(size, True)
    half = (round(_width(text, font)) + height - 4) // 2
    _round(image, (centre - half, cy - height // 2, centre + half, cy + height // 2), height // 2, colour)
    _write(draw, centre, cy, text, font, WHITE, align='centre')
    return 2 * half


def _goal(image, draw, assets, module, line, right, cy):
    """Draw the card line as a goal and return the left edge it occupies."""
    colour = MODULE_COLORS[module]
    before, arrow, after = line.partition(' → ')
    if arrow and module in STATE_ICONS:
        small, large = _state(assets, module, before, 48, True), _state(assets, module, after, 72)
        if small and large:
            return _step(image, draw, right, cy, small, large)
    if arrow and module == 'pb':
        target = _write(draw, right, cy - 14, after, _font(40, True), colour, align='right', box='0')
        current = _write(draw, right, cy + 27, f'当前 {before}', _font(24), TEXT_SUB, align='right', box='0')
        return right - max(target, current)
    head, dot, tail = line.partition(' · ')
    if head and dot and module == 'specialist':
        small = _font(24)
        block = max(round(_width(head, _font(32, True))) + 48, round(_width(tail, small)))
        _chip(image, draw, right - block // 2, cy - 15, head, colour, 32, 52)
        _write(draw, right - block // 2, cy + 33, tail, small, TEXT_SUB, align='centre')
        return right - block
    text, font = _fit(draw, line, PANEL_WIDTH // 2, range(32, 23, -1))
    return right - _write(draw, right, cy, text, font, colour, align='right')


def _achieved(image, draw, assets, module, line, right, cy):
    """The stamp, then what was earned at a smaller size than an open goal."""
    colour = MODULE_COLORS[module]
    stamp = _icon(assets / 'icons/dani/2.png', 66, False, True)
    if stamp:
        image.paste(stamp, (right - stamp.width, cy - stamp.height // 2), stamp)
        right -= stamp.width + 18
    else:
        right -= round(_write(draw, right, cy, '达成', _font(28, True), colour, align='right')) + 18
    earned = _state(assets, module, line, 48)
    if earned:
        image.paste(earned, (right - earned.width, cy - earned.height // 2), earned)
        return right - earned.width
    if module == 'specialist':
        width = round(_width(line, _font(24, True))) + 36
        return right - _chip(image, draw, right - width // 2, cy, line, colour, 24, 40)
    return right - _write(draw, right, cy, line, _font(30, True), colour, align='right', box='0')


def _rewarded(image, draw, right, cy):
    """Mark an achieved row that Makina has paid for; returns the left edge."""
    font = _font(20, True)
    width = round(_width(REWARDED, font)) + 28
    _round(image, (right - width, cy - 16, right, cy + 16), 16, REWARD)
    _write(draw, right - width / 2, cy, REWARDED, font, TEXT_MAIN, align='centre')
    return right - width


def _meta(image, draw, x, cy, card):
    """Song ID for looking the chart up, then how far an open goal has moved."""
    if card.song_id and not card.reward_status:
        x += _write(draw, x, cy, f'ID {card.song_id}', _font(22), TEXT_SUB, box='0') + 16
    if card.progress:
        font = _font(20, True)
        moving = card.done or card.progress.startswith('有进展')
        colour = ADVANCE if moving else '#5C6770'
        width = round(_width(card.progress, font)) + 24
        _round(image, (x, cy - 15, x + width, cy + 15), 15, colour)
        _write(draw, x + 12, cy, card.progress, font, WHITE)
        if card.reward_status:
            _write(draw, x + width + 12, cy, card.reward_status, _font(20), TEXT_SUB)


def _row_height(card):
    return DONE_ROW if card.done and not card.progress else ROW


def _height(section):
    rows = sum(_row_height(card) for card in section.cards)
    return BAND + (rows or ROW) + 2 * INSET


def _panel(image, draw, assets, section, y, heading, *, settlement=False):
    module, cards = section.module, section.cards
    left, right = MARGIN, WIDTH - MARGIN
    height = _height(section)
    done = [card for card in cards if getattr(card, 'done', False)]
    inner = PANEL_WIDTH - 2 * EDGE, height - 2 * EDGE
    body = Image.new('RGB', inner, PAPER)
    body.paste(_pattern(assets, MODULE_TILES[module], (inner[0], BAND - EDGE), MODULE_COLORS[module]))
    wash = ImageDraw.Draw(body, 'RGBA')
    if done and all(not c.progress for c in done):
        wash.rectangle((0, BAND, inner[0], BAND + INSET - EDGE + len(done) * DONE_ROW - 1),
                       fill=(*ImageColor.getrgb(MODULE_COLORS[module]), 22))
    wash.rectangle((0, BAND - EDGE, inner[0], BAND - 1), fill=BLACK)
    _round(image, (left, y + 10, right, y + height + 10), RADIUS, TEXT_MAIN, alpha=64)
    _round(image, (left, y, right, y + height), RADIUS, BLACK)
    _round(image, (left + EDGE, y + EDGE, right - EDGE, y + height - EDGE), RADIUS - EDGE, body)

    band = y + BAND / 2
    _write(draw, left + PAD, band, MODULE_LABELS[module], heading, WHITE, stroke=5)
    more = getattr(section, 'more', 0)
    other_label = '其余记录' if any(c.reward_status for c in cards) else '有进展'
    notes = ([f'已完成 {len(done)} · {other_label} {len(cards)-len(done)}'] if settlement else
             ['候选不足'] if len(cards) < DISPLAY_LIMIT else [])
    if more:
        notes.append(f'另有 {more} 首记录' if settlement else f'另有 {more} 首达成')
    note = ' · '.join(notes) or MODULE_NOTES[module]
    _write(draw, right - PAD, band, note, _font(26, True), WHITE, align='right', stroke=3, stroke_fill=TEXT_MAIN)

    if not cards:
        _write(draw, WIDTH / 2, y + BAND + INSET + ROW / 2, '本轮暂无完成或新进展' if settlement else '这一类暂时没有合适的歌', _font(28), TEXT_SUB, align='centre')
    top = y + BAND + INSET
    title_x = left + PAD + TAG_WIDTH + TITLE_GAP
    for index, card in enumerate(cards):
        finished = getattr(card, 'done', False)
        cy = top + _row_height(card) // 2
        if index:  # rules start at the title, so the difficulty tags read as one unbroken column
            draw.line((title_x if index > len(done) else left + PAD, top, right - PAD, top), fill=RULE, width=2)
        _tag(image, draw, assets, left + PAD, cy, card)
        line, = card.lines
        if finished and not card.progress:
            goal = _achieved(image, draw, assets, module, line, right - PAD, cy)
            if getattr(card, 'rewarded', False):
                goal = _rewarded(image, draw, goal - 18, cy)
            title, font = _fit(draw, card.title, goal - 28 - title_x, range(32, 27, -2))
            _write(draw, title_x, cy, title, font, TEXT_SUB)
        else:
            goal = _goal(image, draw, assets, module, line, right - PAD, cy)
            title, font = _fit(draw, card.title, goal - 28 - title_x, range(38, 29, -2))
            detailed = bool(card.song_id or getattr(card, 'progress', None))
            _write(draw, title_x, cy - 17 if detailed else cy, title, font, TEXT_MAIN)
            if detailed:
                _meta(image, draw, title_x, cy + 28, card)
        top += _row_height(card)
    return y + height


def render_image(sheet, *, assets=None):
    assets = ROOT / 'assets' if assets is None else assets
    rewards = getattr(sheet, 'rewards', 0)
    footer = FOOTER + (56 if rewards else 0)
    height = HEADER + GAP + sum(_height(section) + GAP for section in sheet.sections) + footer - GAP
    display = assets / 'fonts/FZPW_GBK.ttf'
    version = _file_version(display)
    with Image.new('RGB', (WIDTH, height), PAGE) as image:
        draw = ImageDraw.Draw(image, 'RGBA')
        image.paste(_pattern(assets, 'original-bg', (WIDTH, HEADER), '#FF7A33'))
        draw.rectangle((0, HEADER - EDGE, WIDTH, HEADER - 1), fill=BLACK)
        _write(draw, WIDTH / 2, (HEADER - EDGE) / 2, '推荐歌曲 · 结算' if getattr(sheet, 'settlement', False) else '推荐歌曲', _load_font(display, 70 if getattr(sheet, 'settlement', False) else 84, 0, version), WHITE,
               align='centre', stroke=6)
        heading = _load_font(display, 50, 0, version)
        y = HEADER + GAP
        for section in sheet.sections:
            y = _panel(image, draw, assets, section, y, heading, settlement=getattr(sheet, 'settlement', False)) + GAP
        if rewards:
            _write(draw, WIDTH / 2, y + 22, REWARD_NOTE.format(rewards), _font(28, True), TEXT_MAIN, align='centre')
            y += 56
        hint, font = ('结算已完成，接下来是新的推荐' if getattr(sheet, 'settlement', False) else '换歌请发送「推荐歌曲 换一批」'), _font(28, True)
        half, cy = round(_width(hint, font) / 2) + 40, y + (height - y) // 2 - 6
        _round(image, (WIDTH // 2 - half, cy - 34, WIDTH // 2 + half, cy + 34), 34, TEXT_MAIN)
        _write(draw, WIDTH / 2, cy, hint, font, WHITE, align='centre')
        with BytesIO() as data:
            with phase('image.encode_png'):
                image.save(data, format='PNG')
            return data.getvalue()
