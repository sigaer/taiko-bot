"""Render already-guarded player copy as a readable text card."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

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
    title = ImageFont.truetype(str(font_path), 36)
    body = ImageFont.truetype(str(font_path), 30)
    lines = []
    for index, paragraph in enumerate(reply.text.splitlines()):
        font = title if index == 0 else body
        if not paragraph:
            lines.append(('', font, 24))
        else:
            lines.extend((line, font, 54 if index == 0 else 46) for line in _wrap(paragraph, font, 952))
    height = 88 + sum(step for _, _, step in lines)
    if height > 6000:
        raise ValueError('Makina text card exceeds its height budget')
    card = Image.new('RGB', (1040, height), '#fbfaf7')
    draw = ImageDraw.Draw(card)
    draw.rectangle((0, 0, 1039, 7), fill='#31736c')
    y = 42
    for index, (line, font, step) in enumerate(lines):
        draw.text((44, y), line, font=font, fill='#20554f' if index == 0 else '#273732')
        y += step
    output = BytesIO()
    card.save(output, format='PNG', optimize=True)
    output.seek(0)
    return output


def available_font(center):
    for path in (Path('/usr/share/fonts/SourceHanSansCN-Medium.otf'),
                 Path(center) / 'assets/fonts/FZPW_GBK.ttf'):
        if path.is_file():
            return path
    raise FileNotFoundError('Makina display font unavailable')
