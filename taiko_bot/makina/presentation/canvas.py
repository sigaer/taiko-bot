"""Measured drawing surface shared by every Makina picture.

Layouts place shapes and text in logical 1040-wide pixels. Every string that
reaches the picture is collected so the caller can run the visible-copy guard
over exactly what the player will see.
"""
from functools import lru_cache
from io import BytesIO
from threading import local
from pathlib import Path
import re
from taiko_bot.runtime.request_timing import phase

from PIL import Image, ImageDraw, ImageFont

from .theme import ThemeDisplay, tint

WIDTH = 1040
MARGIN = 48
INNER = WIDTH - 2 * MARGIN
MAX_HEIGHT = 12000

GROUND, CARD, INK, BODY, MUTED = '#F2F5F3', '#FFFFFF', '#14302A', '#3F5750', '#586D66'
TEAL, TEAL_SOFT, MINT, TRACK, RULE, NEUTRAL = '#1F5C53', '#7FB8A8', '#E8F1ED', '#DDEBE5', '#D5E0DB', '#EEF2F0'
SAND, SAND_TINT, SAND_INK, SAND_TEXT = '#E8A21A', '#FCEFD2', '#5E3F00', '#7A5200'
CORAL, CORAL_TINT, CORAL_INK = '#D9573A', '#FBE6DF', '#9A3520'
HERO_TEXT, HERO_MUTED = '#E4F2EB', '#A9D3C6'

_TOKEN = re.compile(r'「(?:makina|推荐歌曲|更新hiroba|taikoupdate)[^「」\n]{0,36}」|[\x21-\x7e]+(?:(?:★|(?<=\d) 分)[）】」』，。、？！…]*)?|.', re.S)
_CLOSING = '，。！？、；：」』）》…'
_SPARKLE = ((0, -10), (2.5, -2.5), (10, 0), (2.5, 2.5), (0, 10), (-2.5, 2.5), (-10, 0), (-2.5, -2.5))
_CHECK = ((-7, 0), (-2, 5), (7, -5))
# When only one weight is installed, heavier text is drawn with a same-colour outline.
_STROKE = {'medium': 0.0, 'bold': 0.022, 'heavy': 0.032}


_thread_fonts = local()


def _load_font(file, revision, size):
    # Keep each FreeType face on one rendering thread. Only public font
    # resources enter this bounded cache, keyed by their filesystem version.
    if not hasattr(_thread_fonts, 'load'):
        _thread_fonts.load = lru_cache(maxsize=24)(
            lambda path, version, pixels: ImageFont.truetype(str(path), pixels))
    return _thread_fonts.load(file, revision, size)


class Fonts:
    def __init__(self, path):
        path = Path(path)
        self._files = {'medium': path}
        for weight, names in (('bold', ('Bold',)), ('heavy', ('Heavy', 'Black'))):
            for name in names:
                sibling = path.with_name(path.name.replace('Medium', name))
                if sibling != path and sibling.is_file():
                    self._files[weight] = sibling
                    break
        self._cache = {}
        self._versions = {}
        for file in self._files.values():
            stat = file.stat()
            self._versions[file] = (stat.st_dev, stat.st_ino, stat.st_ctime_ns)

    def get(self, size, weight):
        key = (size, weight)
        if key not in self._cache:
            file, ratio = self._files.get(weight), 0.0
            if file is None and weight == 'heavy' and 'bold' in self._files:
                file, ratio = self._files['bold'], 0.015
            elif file is None:
                file, ratio = self._files['medium'], _STROKE[weight]
            stroke = max(1, round(size * ratio)) if ratio else 0
            self._cache[key] = (_load_font(file, self._versions[file], size), stroke)
        return self._cache[key]


class Canvas:
    def __init__(self, fonts, player='', theme=None):
        self.fonts = fonts
        self.theme = theme or ThemeDisplay()  # what the player is wearing; colours follow it when drawing
        self.player = player  # whose picture this is; drawn on the top line by parts.eyebrow
        self.clickable = False
        self.ops = []
        self.strings = []

    # Measurement always uses the 2x fonts so layout does not depend on the output scale.
    def measure(self, text, size, weight='medium'):
        font, stroke = self.fonts.get(size * 2, weight)
        return font.getlength(text) / 2 + stroke

    def wrap(self, text, size, weight, width, max_lines=None):
        lines = []
        for paragraph in str(text).splitlines() or ['']:
            # Most facts, controls and role lines already fit. Measure them
            # once instead of shaping each growing prefix twice.
            if self.measure(paragraph, size, weight) <= width:
                lines.append(paragraph)
                continue
            first = len(lines)
            line = ''
            for token in _TOKEN.findall(paragraph):
                if line and self.measure(line + token, size, weight) > width:
                    if token in _CLOSING and len(line) > 1 and ord(line[-1]) > 126:
                        token, line = line[-1] + token, line[:-1]  # never start a line with closing punctuation
                    lines.append(line.rstrip())
                    line = '' if token == ' ' else token
                else:
                    line += token
                while self.measure(line, size, weight) > width and len(line) > 1:
                    cut = len(line) - 1
                    while cut > 1 and self.measure(line[:cut], size, weight) > width:
                        cut -= 1
                    lines.append(line[:cut])
                    line = line[cut:]
            score_only = re.fullmatch(r'[0-9][0-9,]* ?分[。！？…]*', line)
            if len(lines) > first and (len(line) <= 3 or score_only) and not (max_lines and len(lines) >= max_lines):
                # A one-character tail reads poorly in a chat thumbnail. Move
                # a whole final phrase if it fits, including the label above
                # a numeric score even when its unit was kept with the number.
                left = lines[-1]
                prefix = paragraph[:-len(line)] if line else paragraph
                spaces = prefix[len(prefix.rstrip()):]
                cuts = [i + 1 for i, char in enumerate(left[:-2]) if char in '。！？']
                if not cuts:
                    cuts = [i + 1 for i, char in enumerate(left[:-2]) if char in '，、']
                for cut in sorted(cuts, key=lambda i: abs(len(left) + len(line) - 2 * i)):
                    rest = left[cut:] + spaces + line
                    if cut >= 4 and rest[0] not in _CLOSING and self.measure(rest, size, weight) <= width:
                        lines[-1], line = left[:cut], rest
                        break
            lines.append(line)
        if max_lines and len(lines) > max_lines:
            last = lines[max_lines - 1]
            while last and self.measure(last + '…', size, weight) > width:
                last = last[:-1]
            lines = lines[:max_lines - 1] + [last + '…']
        return lines

    def text(self, x, y, text, size, color, weight='medium', anchor='l', line=None):
        """Draw one line whose line box starts at y; returns the line height."""
        line = line or round(size * 1.35)
        if text:
            self.strings.append(text)
            self.ops.append(('text', x, y + line / 2, text, size, weight, color, anchor))
        return line

    def paragraph(self, x, y, text, size, color, weight='medium', width=INNER, line=None, max_lines=None):
        line = line or round(size * 1.45)
        lines = self.wrap(text, size, weight, width, max_lines)
        for index, value in enumerate(lines):
            self.text(x, y + index * line, value, size, color, weight, line=line)
        return len(lines) * line

    def spaced(self, x, y, text, size, color, weight='bold', spacing=5, line=None):
        self.strings.append(text)
        line = line or round(size * 1.35)
        for char in text:
            if char != ' ':
                self.ops.append(('text', x, y + line / 2, char, size, weight, color, 'l'))
            x += self.measure(char, size, weight) + spacing
        return line

    def rect(self, x, y, w, h, fill=None, radius=0, outline=None, width=0):
        self.ops.append(('rect', x, y, x + w, y + h, radius, fill, outline, width))

    def circle(self, cx, cy, r, fill=None, outline=None, width=0):
        self.ops.append(('ellipse', cx - r, cy - r, cx + r, cy + r, fill, outline, width))

    def bar(self, x, y, w, ratio, fill=TEAL, track=TRACK, h=16):
        self.rect(x, y, w, h, track, h / 2)
        ratio = max(0.0, min(1.0, ratio))
        if ratio:
            self.rect(x, y, max(h, w * ratio), h, fill, h / 2)

    def sparkle(self, cx, cy, size, color=SAND):
        self.ops.append(('polygon', tuple((cx + px * size / 20, cy + py * size / 20) for px, py in _SPARKLE), color))

    def check(self, cx, cy, size, color, width=3):
        points = tuple((cx + px * size / 24, cy + py * size / 24) for px, py in _CHECK)
        self.ops.append(('stroke', points, color, width * size / 24))

    def pill(self, x, y, text, fg, bg, *, h=48, size=26, weight='medium', pad=20, right=False, icon=None):
        """A status label. With right=True, x is the right edge. Returns its width."""
        extra = h * 0.5 + 8 if icon else 0
        w = self.measure(text, size, weight) + 2 * pad + extra
        left = x - w if right else x
        self.rect(left, y, w, h, bg, h / 2)
        if icon == 'check':
            self.check(left + pad + h * 0.25, y + h / 2, h * 0.5, fg)
        elif icon == 'sparkle':
            self.sparkle(left + pad + h * 0.25, y + h / 2, h * 0.46, '#C98A12')
        elif icon == 'dot':
            self.circle(left + pad + h * 0.25, y + h / 2, h * 0.16, fg)
        self.text(left + pad + extra, y, text, size, fg, weight, line=h)
        return w

    def image(self, x, y, w, h, source, crop=None, circle=False):
        self.ops.append(('image', x, y, w, h, source, crop, circle))

    def render(self, height, background=GROUND, *, interactive=False):
        height = int(round(height))
        if height > MAX_HEIGHT:
            raise ValueError('Makina image exceeds its height budget')
        scale = 2 if height <= 6000 else 1
        picture = self.raster(WIDTH, height, background, scale)
        if scale != 1:
            picture = picture.reduce(scale)
        output = BytesIO()
        with phase('render.png_encode'):
            if interactive:
                from . import scene_png
                scene_png.write(picture, output)
            else:
                picture.save(output, format='PNG', compress_level=6)
        output.seek(0)
        return output

    def raster(self, width, height, background=GROUND, scale=2):
        """Draw everything so far at scale, in the equipped palette and with the dressed portrait."""
        from . import art
        look = self.theme

        def ink(value):
            return tint(look.palette, value) if look.palette else value

        picture = Image.new('RGB', (width * scale, height * scale), ink(background))
        draw = ImageDraw.Draw(picture)

        def px(value):
            return int(round(value * scale))

        for op in self.ops:
            kind = op[0]
            if kind == 'rect':
                _, x0, y0, x1, y1, radius, fill, outline, width = op
                draw.rounded_rectangle((px(x0), px(y0), px(x1) - 1, px(y1) - 1), radius=px(radius), fill=ink(fill),
                                       outline=ink(outline), width=px(width))
            elif kind == 'ellipse':
                _, x0, y0, x1, y1, fill, outline, width = op
                draw.ellipse((px(x0), px(y0), px(x1) - 1, px(y1) - 1), fill=ink(fill), outline=ink(outline),
                             width=px(width))
            elif kind == 'polygon':
                draw.polygon([(px(x), px(y)) for x, y in op[1]], fill=ink(op[2]))
            elif kind == 'stroke':
                points, width = [(px(x), px(y)) for x, y in op[1]], max(1, px(op[3]))
                draw.line(points, fill=ink(op[2]), width=width, joint='curve')
                for cx, cy in (points[0], points[-1]):
                    draw.ellipse((cx - width / 2, cy - width / 2, cx + width / 2, cy + width / 2), fill=ink(op[2]))
            elif kind == 'text':
                _, x, y, text, size, weight, color, anchor = op
                font, stroke = self.fonts.get(size * scale, weight)
                color = ink(color)
                draw.text((px(x), px(y)), text, font=font, fill=color, anchor=anchor + 'm',
                          stroke_width=stroke, stroke_fill=color)
            elif kind == 'image':
                _, x, y, w, h, source, crop, circle = op
                if source.mode == 'RGB' and not crop and not circle:  # a full scene has no transparency to blend
                    picture.paste(source.resize((px(w), px(h)), Image.BICUBIC), (px(x), px(y)))
                    continue
                source = art.dress(source, look)
                unit = source.info.get('unit', 1)  # dressed portraits are larger; crops stay in 160 x 260 units
                crop = crop and tuple(value * unit for value in crop)
                tile = (source.crop(crop) if crop else source).convert('RGBA').resize((px(w), px(h)), Image.LANCZOS)
                mask = tile.getchannel('A')
                if circle:
                    clip = Image.new('L', tile.size, 0)
                    ImageDraw.Draw(clip).ellipse((0, 0, tile.width - 1, tile.height - 1), fill=255)
                    mask = Image.composite(mask, clip, clip)
                picture.paste(tile, (px(x), px(y)), mask)
        return picture
