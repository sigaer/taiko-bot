"""Shared, measured card layout for practice lists, collections and the album."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import copy
from .models import Card, Panel, RenderedReply
from .safety import check_visible


def _wrap(text, font, width):
    for paragraph in text.splitlines():
        line = ''
        for char in paragraph:
            if line and font.getlength(line + char) > width:
                yield line
                line = ''
            line += char
        yield line


def practice_card(text):
    title, *blocks = text.split('\n\n')
    panels = []
    level = ''
    for block in blocks:
        if block in copy.LEVELS.values():
            level = block
            continue
        lines = block.splitlines()
        if len(lines) >= 2:
            label = ' · '.join(filter(None, (level, lines[0])))
            panels.append(Panel(label, lines[1], '\n'.join(lines[2:])))
        elif lines:
            panels.append(Panel(level, lines[0]))
    return Card(title, '', tuple(panels))


def render_text_image(reply, font_path):
    if not isinstance(reply, RenderedReply):
        raise TypeError('Makina image requires a RenderedReply DTO')
    card = reply.card or practice_card(reply.text)
    transcript = card.transcript()
    check_visible(transcript, reply.controls)
    check_visible(reply.text)
    check_visible(reply.caption)
    if len(transcript) > 12000:
        raise ValueError('Makina image exceeds its text budget')

    fonts = {size: ImageFont.truetype(str(font_path), size) for size in (28, 30, 38, 48)}
    text_runs, panels, badges, bars = [], [], [], []
    y = 34

    def add(text, x, width, size, color):
        nonlocal y
        for line in _wrap(text, fonts[size], width):
            text_runs.append((x, y, line, size, color))
            y += size * 3 // 2

    add(card.title, 48, 944, 48, '#ffffff')
    if card.subtitle:
        add(card.subtitle, 48, 944, 30, '#e4f2eb')
    header_end = y + 26
    y = header_end + 28
    left = 108 if card.timeline else 72
    for panel in card.panels:
        top = y
        y += 24
        badge_width = 0
        if panel.status:
            badge_width = int(fonts[28].getlength(panel.status)) + 32
            badges.append(((970 - badge_width, y, 970, y + 48), panel.complete))
            text_runs.append((986 - badge_width, y + 2, panel.status, 28,
                              '#ffffff' if panel.complete else '#4e584e'))
        add(panel.label, left, 952 - left - badge_width, 28, '#38665d')
        y = max(y, top + (76 if badge_width else 24))
        add(panel.title, left, 968 - left, 38, '#162c27')
        if panel.body:
            y += 6
            add(panel.body, left, 968 - left, 30, '#40574f')
        if panel.progress:
            value, target = panel.progress
            ratio = max(0, min(1, value / target)) if target else 0
            y += 14
            bars.append((y, int(896 * ratio)))
            y += 10
        y += 24
        panels.append((left - 34, top, 1002, y))
        y += 18
    height = y + 14
    if height > 12000:
        raise ValueError('Makina image exceeds its height budget')
    canvas = Image.new('RGB', (1040, height), '#f5f6f1')
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 1039, header_end), fill='#215b53')
    if card.timeline and panels:
        dates = [box[1] + 46 for box in panels]
        draw.line((40, dates[0], 40, dates[-1]), fill='#98b8a9', width=4)
        for center in dates:
            draw.ellipse((30, center - 10, 50, center + 10), fill='#31736c', outline='#f5f6f1', width=2)
    for box in panels:
        draw.rounded_rectangle(box, radius=18, fill='#ffffff', outline='#d1ded7', width=2)
    for box, complete in badges:
        draw.rounded_rectangle(box, radius=16, fill='#286352' if complete else '#e9ede7')
    for top, filled in bars:
        draw.rounded_rectangle((72, top, 968, top + 9), radius=4, fill='#dce7e0')
        if filled:
            draw.rounded_rectangle((72, top, 72 + filled, top + 9), radius=4, fill='#31736c')
    for x, top, line, size, color in text_runs:
        draw.text((x, top), line, font=fonts[size], fill=color)
    output = BytesIO()
    canvas.save(output, format='PNG')
    output.seek(0)
    return output


def available_font(center):
    for path in (Path('/usr/share/fonts/SourceHanSansCN-Medium.otf'),
                 Path(center) / 'assets/fonts/FZPW_GBK.ttf'):
        if path.is_file():
            return path
    raise FileNotFoundError('Makina display font unavailable')
