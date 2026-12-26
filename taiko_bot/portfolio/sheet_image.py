"""Render the four recommendation modules as one phone-width song list.

Each module is a banner cut from the game's genre pattern followed by one row
per song. A row reads left to right: difficulty tag, title over its song ID,
then the goal drawn with the game's own score badges and crowns where the card
line names them. A goal that stands achieved is a tinted row carrying the pass
stamp and a green ticked marker; an open goal that has advanced carries a green
marker with the share of its score gap already closed.
"""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Callable, NamedTuple

from PIL import Image, ImageColor, ImageDraw, ImageFont

from taiko_application.dani.common import BLACK, TEXT_MAIN, TEXT_SUB, WHITE
from taiko_bot.runtime.player.center.recommendation_support.font_fallback import draw_text, font_runs, text_bbox
from taiko_bot.runtime.player.center.recommendation_support.paths import ROOT
from .bot import LABELS
from .sheet_title import title_lines
from taiko_bot.runtime.request_timing import phase

WIDTH, MARGIN, PAD = 1080, 40, 36
HEADER, BAND, ROW, DONE_ROW, GAP, FOOTER = 150, 92, 116, 84, 52, 140
INSET = 10  # air between a banner or the panel edge and its first or last row
PANEL_WIDTH = WIDTH - 2 * MARGIN
RADIUS, EDGE = 30, 5
TAG_WIDTH, TITLE_GAP = 130, 22
NAME_SIZES = (34, 30, 26)
PAGE, PAPER = (255, 241, 196), (255, 253, 248)
RULE = (*TEXT_MAIN, 30)
ADVANCE = '#2B9A58'
LEVEL_COLORS = {'轻松': '#4C9A7A', '适当': '#2F6FB5', '挑战': '#C8452B'}

MODULE_LABELS = {**LABELS, 'pb': '刷分', 'specialist': '专项与探索'}
MODULE_NOTES = {'pb': '刷新自己的最高分', 'flag': '再升一档成绩徽章', 'specialist': '按卡片目标练习', 'crown': '拿下更高一级皇冠'}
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
        # Fonts and artwork are mounted binary assets, not PG scoring inputs.
        info = path.stat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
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


def _rounded_mask(size, radius, alpha, scale):
    mask = Image.new('L', (size[0] * scale, size[1] * scale))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * scale, fill=alpha)
    return mask.reduce(scale)


@lru_cache(maxsize=12)
def _corners(radius, alpha, scale):
    # A straight segment between arcs preserves Pillow's rounded_rectangle rasterization.
    side = 2 * radius + 2
    mask = _rounded_mask((side, side), radius, alpha, scale)
    corners = []
    for x in (0, 1):
        for y in (0, 1):
            left, top = x * (side - radius), y * (side - radius)
            corners.append((x, y, mask.crop((left, top, left + radius, top + radius))))
    return corners


def _round(image, box, radius, fill, *, alpha=255, scale=3):
    """Supersample only the curved edges of large panels."""
    left, top, right, bottom = map(round, box)
    width, height = right - left, bottom - top
    if min(width, height) >= 2 * radius + 2:
        mask = Image.new('L', (width, height), alpha)
        for x, y, corner in _corners(radius, alpha, scale):
            mask.paste(corner, (x * (width - radius), y * (height - radius)))
    else:
        mask = _rounded_mask((width, height), radius, alpha, scale)
    image.paste(fill, (left, top), mask)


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


class Goal(NamedTuple):
    width: float
    paint: Callable


def _text_goal(text, font, colour, box='国'):
    return Goal(_width(text, font), lambda img, d, x, y:
                _write(d, x, y, text, font, colour, align='right', box=box))


def _icon_goal(icon):
    return Goal(icon.width, lambda img, d, x, y:
                img.paste(icon, (round(x - icon.width), y - icon.height // 2), icon))


def _alongside(left, right, gap):
    def paint(img, d, x, y):
        left.paint(img, d, x - right.width - gap, y)
        right.paint(img, d, x, y)
    return Goal(left.width + gap + right.width, paint)


def _pill_goal(text, colour, size, height):
    width = round(_width(text, _font(size, True))) + height - 4
    return Goal(width, lambda img, d, x, y: _chip(img, d, x - width/2, y, text, colour, size, height))


def _goal(draw, assets, module, line):
    colour = MODULE_COLORS[module]
    before, arrow, after = line.partition(' → ')
    if arrow and module in STATE_ICONS:
        small, large = _state(assets, module, before, 48, True), _state(assets, module, after, 72)
        if small and large:
            return Goal(small.width + large.width + 38, lambda img, d, x, y: _step(img, d, x, y, small, large))
    if arrow and module == 'pb':
        target = _text_goal(after, _font(40, True), colour, '0')
        current = _text_goal(f'当前 {before}', _font(24), TEXT_SUB, '0')
        def score(img, d, x, y):
            target.paint(img, d, x, y - 14)
            current.paint(img, d, x, y + 27)
        return Goal(max(target.width, current.width), score)
    head, dot, tail = line.partition(' · ')
    if head and dot and module == 'specialist':
        small = _font(24)
        block = max(round(_width(head, _font(32, True))) + 48, round(_width(tail, small)))
        def practice(img, d, x, y):
            _chip(img, d, x - block/2, y - 15, head, colour, 32, 52)
            _write(d, x - block/2, y + 33, tail, small, TEXT_SUB, align='centre')
        return Goal(block, practice)
    text, font = _fit(draw, line, PANEL_WIDTH // 2, range(32, 23, -1))
    return _text_goal(text, font, colour)


def _achieved(assets, module, line, golden=False):
    """What the player now holds, then the pass stamp. A held card names both sides of its goal."""
    colour = MODULE_COLORS[module]
    stamp = _icon(assets / f'icons/dani/{3 if golden else 2}.png', 66, False, True)
    badge = _icon_goal(stamp) if stamp else _text_goal('金合格' if golden else '达成', _font(28, True), colour)
    before, arrow, after = line.partition(' → ')
    held = after if arrow and before == '待确认' else before
    icon = _state(assets, module, held, 56 if arrow else 48)
    if icon:
        earned = _icon_goal(icon)
    elif module == 'specialist':
        earned = _pill_goal(held.removesuffix(' · 已游玩1次'), colour, 24, 40)
    elif arrow and module == 'pb':
        best = _text_goal(held, _font(36, True), colour, '0')
        target = _text_goal(f'目标 {after}', _font(22), TEXT_SUB, '0')
        def score(img, d, x, y):
            best.paint(img, d, x, y - 13)
            target.paint(img, d, x, y + 24)
        earned = Goal(max(best.width, target.width), score)
    else:
        earned = _text_goal(held, _font(30, True), colour, '0')
    return _alongside(earned, badge, 18)


def _meta(image, draw, x, cy, card):
    """Song ID for looking the chart up, then where a held goal stands."""
    if card.song_id:
        x += _write(draw, x, cy, f'ID {card.song_id}', _font(22), TEXT_SUB, box='0') + 16
    if card.progress:
        font = _font(20, True)
        moving = card.done or card.progress.startswith('有进展')
        colour = ADVANCE if moving else '#5C6770'
        tick = 22 if card.done else 0  # drawn, so it never depends on a font carrying the glyph
        width = round(_width(card.progress, font)) + 24 + tick
        _round(image, (x, cy - 15, x + width, cy + 15), 15, colour)
        if tick:
            draw.line(((x + 12, cy), (x + 18, cy + 6), (x + 28, cy - 6)), fill=WHITE, width=4, joint='curve')
        _write(draw, x + 12 + tick, cy, card.progress, font, WHITE)
        x += width + 12
    if card.level:
        _chip(image, draw, x + (round(_width(card.level, _font(20, True))) + 26) // 2, cy, card.level,
              LEVEL_COLORS[card.level], 20, 30)


class Row(NamedTuple):
    goal: Goal
    lines: tuple
    font: ImageFont.FreeTypeFont
    height: int


def _layout(draw, assets, section):
    rows = []
    fonts = [_font(size, True) for size in (38, 34, 30)]
    for card in section.cards:
        line, = card.lines
        if card.done:
            goal = _achieved(assets, section.module, line, card.golden)
        else:
            goal = _goal(draw, assets, section.module, line)
        width = PANEL_WIDTH - 2 * PAD - TAG_WIDTH - TITLE_GAP - 28 - goal.width
        lines, font = title_lines(card.title, width, fonts, _width)
        base = DONE_ROW if card.done and not (card.song_id or card.progress) else ROW
        height = base + (len(lines) - 1) * (font.size + 2) + (36 if card.progress else 0)
        rows.append(Row(goal, lines, font, height))
    return rows


def _height(rows):
    return BAND + (sum(row.height for row in rows) or ROW) + 2 * INSET


def _panel(image, draw, assets, section, rows, y, heading, *, settlement=False):
    module, cards = section.module, section.cards
    left, right = MARGIN, WIDTH - MARGIN
    height = _height(rows)
    done = [card for card in cards if getattr(card, 'done', False)]
    inner = PANEL_WIDTH - 2 * EDGE, height - 2 * EDGE
    body = Image.new('RGB', inner, PAPER)
    body.paste(_pattern(assets, MODULE_TILES[module], (inner[0], BAND - EDGE), MODULE_COLORS[module]))
    wash = ImageDraw.Draw(body, 'RGBA')
    edge = BAND + INSET - EDGE
    for index, (card, row) in enumerate(zip(cards, rows)):
        if getattr(card, 'done', False):  # the first and last rows also take the panel's inner margin
            wash.rectangle((0, edge if index else BAND, inner[0],
                            edge + row.height - 1 if index < len(rows) - 1 else inner[1]),
                           fill=(*ImageColor.getrgb(MODULE_COLORS[module]), 22))
        edge += row.height
    wash.rectangle((0, BAND - EDGE, inner[0], BAND - 1), fill=BLACK)
    _round(image, (left, y + 10, right, y + height + 10), RADIUS, TEXT_MAIN, alpha=64)
    _round(image, (left, y, right, y + height), RADIUS, BLACK)
    _round(image, (left + EDGE, y + EDGE, right - EDGE, y + height - EDGE), RADIUS - EDGE, body)

    band = y + BAND / 2
    _write(draw, left + PAD, band, MODULE_LABELS[module], heading, WHITE, stroke=5)
    more = getattr(section, 'more', 0)
    notes = []
    if settlement:
        rest = len(cards) - len(done)
        notes.append(f'已达成 {len(done)}' + (f' · 尚未达成 {rest}' if rest else ''))
    elif any(card.progress for card in cards):  # a held sheet: how much of this module is done
        active = sum(not card.reference for card in cards)
        if active:
            notes.append(f'已达成 {len(done)}/{active}')
        if active < len(cards):
            notes.append(f'参考 {len(cards) - active} 首')
    if more:
        notes.append(f'另有 {more} 首记录' if settlement else f'另有 {more} 首达成')
    note = ' · '.join(notes) or MODULE_NOTES[module]
    _write(draw, right - PAD, band, note, _font(26, True), WHITE, align='right', stroke=3, stroke_fill=TEXT_MAIN)

    if not cards:
        empty = '暂时没有适合的练习曲' if module == 'specialist' else '暂时没有合适的目标'
        _write(draw, WIDTH / 2, y + BAND + INSET + ROW / 2, '本轮暂无完成或新进展' if settlement else empty, _font(28), TEXT_SUB, align='centre')
    top = y + BAND + INSET
    title_x = left + PAD + TAG_WIDTH + TITLE_GAP
    for index, (card, row) in enumerate(zip(cards, rows)):
        finished = getattr(card, 'done', False)
        cy = top + row.height // 2
        if index:  # rules start at the title, so the difficulty tags read as one unbroken column
            beside = finished or getattr(cards[index - 1], 'done', False)
            draw.line((left + PAD if beside else title_x, top, right - PAD, top), fill=RULE, width=2)
        _tag(image, draw, assets, left + PAD, cy, card)
        row.goal.paint(image, draw, right - PAD, cy - (12 if card.progress else 0))
        lines, font = row.lines, row.font
        meta = bool(card.song_id or card.progress)
        centre = cy - (17 if meta else 0)
        shade = TEXT_SUB if finished and not card.progress else TEXT_MAIN
        for i, title in enumerate(lines):
            _write(draw, title_x, centre + (i - (len(lines) - 1)/2) * (font.size + 2),
                   title, font, shade)
        if meta:
            _meta(image, draw, title_x, top + row.height - 19, card)
        top += row.height
    return y + height


def warm_templates():
    assets = ROOT / 'assets'
    display = assets / 'fonts/FZPW_GBK.ttf'
    # Resolve versioned font coverage once, without a player name or goal.
    for font in (_font(28, True), _font(28), _load_font(display, 72, 0, _file_version(display))):
        _width('推荐歌曲', font)
    _pattern(assets, 'original-bg', (WIDTH, HEADER), '#FF7A33')
    for module, tile in MODULE_TILES.items():
        _pattern(assets, tile, (PANEL_WIDTH - 2 * EDGE, BAND - EDGE), MODULE_COLORS[module])


def render_image(sheet, *, assets=None):
    assets = ROOT / 'assets' if assets is None else assets
    footer = FOOTER
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    layouts = [_layout(measure, assets, section) for section in sheet.sections]
    height = HEADER + sum(_height(rows) + GAP for rows in layouts) + footer
    display = assets / 'fonts/FZPW_GBK.ttf'
    version = _file_version(display)
    with Image.new('RGB', (WIDTH, height), PAGE) as image:
        draw = ImageDraw.Draw(image, 'RGBA')
        image.paste(_pattern(assets, 'original-bg', (WIDTH, HEADER), '#FF7A33'))
        draw.rectangle((0, HEADER - EDGE, WIDTH, HEADER - 1), fill=BLACK)
        settlement, player = getattr(sheet, 'settlement', False), getattr(sheet, 'player', '')
        title = '推荐歌曲 · 结算' if settlement else '推荐歌曲'
        if player:
            # Several players share one chat; the name under the title says whose sheet this is.
            _write(draw, WIDTH / 2, 56, title, _load_font(display, 60 if settlement else 72, 0, version), WHITE,
                   align='centre', stroke=6)
            name, font = _fit(draw, player, PANEL_WIDTH, NAME_SIZES)
            _write(draw, WIDTH / 2, 116, name, font, WHITE, align='centre', stroke=4)
        else:
            _write(draw, WIDTH / 2, (HEADER - EDGE) / 2, title, _load_font(display, 70 if settlement else 84, 0, version),
                   WHITE, align='centre', stroke=6)
        heading = _load_font(display, 50, 0, version)
        y = HEADER + GAP
        for section, rows in zip(sheet.sections, layouts):
            y = _panel(image, draw, assets, section, rows, y, heading, settlement=getattr(sheet, 'settlement', False)) + GAP
        reached = any(getattr(card, 'done', False) for section in sheet.sections for card in section.cards)
        hint = ('结算已完成，接下来是新的推荐' if getattr(sheet, 'settlement', False)
                else '发送「推荐歌曲 换一批」结算已达成目标并换歌' if reached else '换歌请发送「推荐歌曲 换一批」')
        if any(card.reference for section in sheet.sections for card in section.cards):
            hint = '参考项不计目标奖励 · 换歌请发送「推荐歌曲 换一批」'
        font = _font(28, True)
        half, cy = round(_width(hint, font) / 2) + 40, y + (height - y) // 2 - 6
        _round(image, (WIDTH // 2 - half, cy - 34, WIDTH // 2 + half, cy + 34), 34, TEXT_MAIN)
        _write(draw, WIDTH / 2, cy, hint, font, WHITE, align='centre')
        with BytesIO() as data:
            with phase('image.encode_png'):
                image.save(data, format='PNG', compress_level=3)
            return data.getvalue()
