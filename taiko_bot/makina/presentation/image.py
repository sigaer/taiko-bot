"""Render already-guarded player copy as a readable text card."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import copy
from .models import RenderedReply
from .safety import check_visible


def _wrap(text, font, width):
    lines, line = [], ''
    for char in text:
        if line and font.getlength(line + char) > width:
            lines.append(line)
            line = ''
        line += char
    return lines + [line]


def render_text_image(reply, font_path):
    if not isinstance(reply, RenderedReply):
        raise TypeError('Makina image requires a RenderedReply DTO')
    check_visible(reply.text, reply.controls)
    if len(reply.text) > 12000:
        raise ValueError('Makina text card exceeds its size budget')

    # The guarded transcript uses a paragraph per heading or practice. Measure
    # each line before drawing so wrapped titles keep their own row height.
    fonts = {size: ImageFont.truetype(str(font_path), size) for size in (30, 32, 38, 46)}
    text_runs, panels = [], []
    y = 44

    def add(text, x, size, color):
        nonlocal y
        for line in _wrap(text, fonts[size], 1040 - x * 2):
            text_runs.append((x, y, line, size, color))
            y += size * 3 // 2

    title, *blocks = reply.text.split('\n\n')
    add(title, 44, 46, '#194c46')
    for block in blocks:
        if block in copy.LEVELS.values():
            y += 26
            add(block, 44, 38, '#215f56')
            y += 12
            continue
        top = y
        y += 22
        for index, paragraph in enumerate(block.splitlines()):
            size, color = ((30, '#465f58'), (38, '#162c27'), (32, '#314940'))[min(index, 2)]
            add(paragraph, 74, size, color)
            y += 4
        y += 16
        panels.append((38, top, 1002, y))
        y += 18
    height = y + 30
    if height > 12000:
        raise ValueError('Makina text card exceeds its height budget')
    card = Image.new('RGB', (1040, height), '#f5f6f1')
    draw = ImageDraw.Draw(card)
    draw.rectangle((0, 0, 1039, 8), fill='#31736c')
    for panel in panels:
        draw.rounded_rectangle(panel, radius=18, fill='#ffffff', outline='#d1ded7', width=2)
    for x, top, line, size, color in text_runs:
        draw.text((x, top), line, font=fonts[size], fill=color)
    output = BytesIO()
    card.save(output, format='PNG')
    output.seek(0)
    return output


def available_font(center):
    for path in (Path('/usr/share/fonts/SourceHanSansCN-Medium.otf'),
                 Path(center) / 'assets/fonts/FZPW_GBK.ttf'):
        if path.is_file():
            return path
    raise FileNotFoundError('Makina display font unavailable')
