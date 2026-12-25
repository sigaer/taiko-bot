"""Original procedural art: hero scenes, memory-card frames, and what Makina wears.

The only official drawing is assets/makina.png. Expressions and outfits are drawn over it here, as a
working stand-in. Commissioned art replaces a stand-in as soon as its file exists under assets/wardrobe/:
    <background id>.png                 1040 x 520, opaque; the left 690 px stay under the page's text
    portrait.<expression>.<outfit>.png  640 x 1040, transparent, same pose and position as makina.png
An empty slot is written as "base". MANIFEST lists every accepted name with its size.
"""
from functools import lru_cache
from math import cos, pi, sin
from pathlib import Path
from random import Random

from PIL import Image, ImageChops, ImageDraw

from .canvas import CARD, MINT, TEAL, WIDTH
from .theme import rgb, tint

ASSETS = Path(__file__).with_name('assets')
SIZE = (160, 260)
UNIT = 4   # dressed portraits are kept at four times the base drawing
SAFE = 690  # hero text ends before this x; nothing lighter than the plain hero may lie left of it
GOLD, RED, SNOW = '#F2C766', '#D2453B', '#F4F8FB'


def _revision(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_ctime_ns


@lru_cache(maxsize=1)
def _base(path, revision):
    with Image.open(path) as image:
        return image.convert('RGBA')


def base():
    path = ASSETS / 'makina.png'
    try:
        return _base(path, _revision(path))
    except OSError:
        return None


def official(name):
    """Commissioned art for this name, or None while the stand-in is still in use."""
    path = ASSETS / 'wardrobe' / (name + '.png')
    try:
        with Image.open(path) as image:
            return image.convert('RGBA') if image.size == MANIFEST.get(name) else None
    except OSError:
        return None


# ---- small drawing helpers -------------------------------------------------------------------------

def _mix(a, b, amount):
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def _petals(cx, cy, r, count, width=.62, turn=-pi / 2):
    for i in range(count):
        angle = turn + 2 * pi * i / count
        yield cx + cos(angle) * r * .55, cy + sin(angle) * r * .55, r * width


def _star(cx, cy, r, points=5, inner=.45, turn=-pi / 2):
    return [(cx + cos(turn + pi * i / points) * r * (inner if i % 2 else 1),
             cy + sin(turn + pi * i / points) * r * (inner if i % 2 else 1)) for i in range(points * 2)]


_LEAF = ((0, -10), (2, -5), (6, -7), (5, -3), (10, -2), (6, 1), (7, 5), (2, 4), (.6, 5), (.6, 10), (-.6, 10),
         (-.6, 5), (-2, 4), (-7, 5), (-6, 1), (-10, -2), (-5, -3), (-6, -7), (-2, -5))


def _leaf(cx, cy, r, turn=0.0):
    c, s = cos(turn) * r / 10, sin(turn) * r / 10
    return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in _LEAF]


class _Paper:
    """An opaque picture drawn at twice its size; colours may carry an alpha."""

    def __init__(self, image, unit):
        self.image, self.unit = image, unit
        self.draw = ImageDraw.Draw(image, 'RGBA')

    def at(self, points):
        return [(x * self.unit, y * self.unit) for x, y in points]

    @staticmethod
    def ink(color, alpha=255):
        return (*(rgb(color) if isinstance(color, str) else color), alpha)

    def poly(self, points, color, alpha=255):
        self.draw.polygon(self.at(points), fill=self.ink(color, alpha))

    def dot(self, x, y, r, color, alpha=255, ry=None):
        u, ry = self.unit, r if ry is None else ry
        self.draw.ellipse(((x - r) * u, (y - ry) * u, (x + r) * u, (y + ry) * u), fill=self.ink(color, alpha))

    def ring(self, x, y, r, color, alpha=255, width=2):
        u = self.unit
        self.draw.ellipse(((x - r) * u, (y - r) * u, (x + r) * u, (y + r) * u), outline=self.ink(color, alpha),
                          width=max(1, round(width * u)))

    def line(self, points, color, alpha=255, width=2):
        self.draw.line(self.at(points), fill=self.ink(color, alpha), width=max(1, round(width * self.unit)),
                       joint='curve')

    def arc(self, x, y, rx, ry, start, end, color, width=2):
        u = self.unit
        self.draw.arc(((x - rx) * u, (y - ry) * u, (x + rx) * u, (y + ry) * u), start, end, fill=self.ink(color),
                      width=max(1, round(width * u)))

    def box(self, x, y, w, h, color, alpha=255, radius=0):
        u = self.unit
        self.draw.rounded_rectangle((x * u, y * u, (x + w) * u, (y + h) * u), radius * u, self.ink(color, alpha))

    def glow(self, x, y, r, color, alpha):
        u, side = self.unit, max(2, round(2 * r * self.unit))
        mask = ImageChops.invert(Image.radial_gradient('L')).point(
            lambda v: 0 if v < 75 else round((v - 75) / 180 * alpha))
        self.image.paste(Image.new('RGB', (side, side), self.ink(color)[:3]),
                         (round((x - r) * u), round((y - r) * u)), mask.resize((side, side), Image.BILINEAR))

    def sky(self, top, bottom, height):
        strip = Image.new('RGB', (1, 64))
        strip.putdata([_mix(top, bottom, i / 63) for i in range(64)])
        self.image.paste(strip.resize((self.image.width, height * self.unit), Image.BICUBIC), (0, 0))


# ---- hero scenes ----------------------------------------------------------------------------------
# Each draws around Makina at (cx, cy) on a hero of the given base colour and height.

def _stage(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (0, 0, 0), .45), base, h)
    for x, lean in ((cx - 210, 60), (cx + 170, -50)):
        p.poly(((x - 10, -10), (x + 14, -10), (cx + 150 + lean / 3, h), (cx - 170 + lean / 3, h)), '#FFF3CF', 34)
        p.dot(x, 2, 20, '#FFF3CF', 230, 9)
    p.dot(cx, h - 26, 210, _mix(base, (255, 243, 207), .35), 255, 40)
    p.dot(cx, h - 30, 170, _mix(base, (255, 243, 207), .55), 255, 28)
    for _ in range(46):
        x, y = rnd.uniform(560, 1040), rnd.uniform(10, h - 50)
        p.box(x, y, 7, 4, rnd.choice((GOLD, '#E98A73', '#BFE3D6', '#FFFFFF')), rnd.randint(110, 230))


def _skyline(p, base, h, cx, cy, rnd, *, low=70, lit=.3):
    for shade, scale in ((.25, 1.25), (.5, .85)):
        x = -10
        while x < WIDTH:
            w, tall = rnd.randint(46, 92), rnd.uniform(.6, 1.15) * low * scale + 24
            p.box(x, h - tall, w, tall, _mix(base, (0, 0, 0), shade))
            if shade == .5:
                for wx in range(int(x) + 10, int(x + w) - 12, 16):
                    for wy in range(int(h - tall) + 12, int(h) - 8, 20):
                        if rnd.random() < lit:
                            p.box(wx, wy, 7, 9, GOLD, 235)
            x += w + rnd.randint(2, 10)


def _night(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (0, 0, 0), .55), _mix(base, (255, 255, 255), .12), h)
    for _ in range(70):
        p.dot(rnd.uniform(0, WIDTH), rnd.uniform(4, h * .55), rnd.uniform(.8, 2.2), '#FFFFFF', rnd.randint(90, 220))
    p.dot(996, 58, 30, '#FBE9B8')
    p.dot(984, 50, 27, _mix(base, (0, 0, 0), .5))
    _skyline(p, base, h, cx, cy, rnd, low=110)


def _honor(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (0, 0, 0), .5), base, h)
    for i in range(24):
        a, b = 2 * pi * i / 24, 2 * pi * (i + .5) / 24
        p.poly(((cx, cy), (cx + cos(a) * 1000, cy + sin(a) * 1000), (cx + cos(b) * 1000, cy + sin(b) * 1000)), GOLD, 44)
    for side in (-1, 1):
        for i in range(9):
            a = pi / 2 - side * (.28 + i * .25)
            x, y = cx + cos(a) * 166, cy + sin(a) * 166
            tip = a - side * .5
            p.poly(((x, y), (x + cos(tip + .5) * 17, y + sin(tip + .5) * 17), (x + cos(tip) * 36, y + sin(tip) * 36),
                    (x + cos(tip - .5) * 17, y + sin(tip - .5) * 17)), GOLD)


def _hills(p, base, h, rows, rnd):
    for color, level, swell in rows:
        phase = rnd.uniform(0, 6)
        p.poly([(0, h + 5)] + [(x, h - level - sin(x / 118 + phase) * swell - sin(x / 47 + phase * 2) * swell * .3)
                               for x in range(0, WIDTH + 21, 20)] + [(WIDTH + 20, h + 5)], color)


def _dawn(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (0, 0, 0), .25), _mix(base, (255, 196, 140), .72), h)
    p.glow(cx - 120, h - 90, 330, '#FFD9A0', 235)
    p.dot(cx - 150, h - 96, 58, '#FFE9BF')
    for y, x, w in ((60, 700, 120), (92, 930, 96), (128, 690, 74)):
        p.box(x, y, w, 10, '#FFE3C4', 120, 5)
    _hills(p, base, h, ((_mix(base, (255, 190, 150), .38), 96, 18), (_mix(base, (255, 190, 150), .14), 66, 15),
                        (_mix(base, (0, 0, 0), .28), 36, 10)), rnd)


def _promise(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (8, 10, 40), .72), _mix(base, (120, 130, 220), .22), h)
    for _ in range(130):
        p.dot(rnd.uniform(0, WIDTH), rnd.uniform(4, h - 30), rnd.uniform(.7, 2), '#FFFFFF', rnd.randint(70, 210))
    chain = ((704, 206), (722, 128), (790, 62), (874, 36), (962, 70), (1010, 150), (998, 236))
    p.line(chain, '#DCE6FF', 120, 1.6)
    for x, y in chain:
        p.poly(_star(x, y, 9, 4, .34), '#FFFFFF')
    for x, y in ((924, 30), (950, 44)):
        p.glow(x, y, 34, GOLD, 170)
        p.poly(_star(x, y, 15, 4, .36), GOLD)
    p.line(((924, 30), (950, 44)), GOLD, 230, 2.4)
    _hills(p, base, h, ((_mix(base, (0, 0, 0), .6), 30, 12),), rnd)


def _ripple(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (0, 0, 0), .12), _mix(base, (0, 0, 0), .3), h)
    for i in range(9):
        p.ring(cx, cy, 160 + i * 38, _mix(base, (255, 255, 255), .5 - i * .05), 255, 7 - i * .6)
    for row in range(3):
        for i in range(-1, 14):
            x, y = i * 84 + row % 2 * 42, h + 14 - row * 24
            for r, share in ((42, .1), (31, .22), (20, .1), (9, .22)):
                p.dot(x, y + 14, r, _mix(base, (0, 0, 0), .42 - share))


def _window(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (30, 16, 10), .35), _mix(base, (30, 16, 10), .15), h)
    left, top, w, tall = 676, 26, 356, h - 120
    p.box(left - 12, top - 12, w + 24, tall + 24, _mix(base, (30, 16, 10), .6), 255, 6)
    pane = Image.new('RGB', (1, 32))
    pane.putdata([_mix((255, 178, 112), (255, 226, 170), i / 31) for i in range(32)])
    u = p.unit
    for col in range(3):
        for row in range(2):
            size = (round((w / 3 - 10) * u), round((tall / 2 - 10) * u))
            p.image.paste(pane.resize(size), (round((left + col * w / 3 + 5) * u), round((top + row * tall / 2 + 5) * u)))
    p.dot(986, top + tall * .36, 28, '#FFF1CC')
    for i in range(3):
        x = 640 + i * 124
        p.poly(((x, h - 64), (x + 92, h - 64), (x + 40, h), (x - 56, h)), '#FFC98C', 120)
    p.box(0, h - 70, WIDTH, 5, _mix(base, (30, 16, 10), .6))


def _neon(p, base, h, cx, cy, rnd):
    p.sky((16, 12, 40), _mix(base, (30, 12, 60), .6), h)
    for i, color in enumerate(('#FF5FA2', '#48D6E8', '#FFD25E', '#9B7BFF')):
        x = 680 + i * 92
        points = ((x, -10), (x, 34 + i * 16), (x + 70, 104 + i * 16), (x + 70, h - 86))
        p.line(points, color, 60, 16)
        p.line(points, color, 255, 5)
        p.line(points, '#FFFFFF', 150, 1.4)
    horizon = h - 86
    p.box(0, horizon, WIDTH, 90, (14, 10, 34))
    for i in range(-9, 22):
        p.line(((cx + (i - 6) * 34, horizon), (cx + (i - 6) * 128, h)), '#48D6E8', 130, 1.6)
    for step in (0, 13, 32, 58):
        p.line(((0, horizon + step), (WIDTH, horizon + step)), '#48D6E8', 150, 1.8)


def _snow(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (6, 14, 40), .6), _mix(base, (170, 200, 230), .3), h)
    _hills(p, base, h, ((_mix(base, (200, 220, 240), .42), 92, 16), (_mix(base, (225, 238, 250), .68), 58, 12)), rnd)
    for x, tall in ((700, 82), (738, 60), (1016, 92)):
        for i in range(3):
            y, half = h - 48 - i * tall * .27, tall * (.36 - i * .08)
            p.poly(((x - half, y), (x + half, y), (x, y - tall * .5)), _mix(base, (4, 30, 34), .55))
            p.poly(((x - half * .45, y - tall * .28), (x + half * .45, y - tall * .28), (x, y - tall * .5)), SNOW, 230)
    p.glow(956, h - 74, 84, '#FFC76B', 190)
    p.box(922, h - 96, 70, 50, '#6B4632')
    p.poly(((910, h - 94), (1004, h - 94), (980, h - 130), (934, h - 130)), SNOW)
    for x in (932, 964):
        p.box(x, h - 82, 18, 20, '#FFD98A')
    _hills(p, base, h, ((SNOW, 30, 8),), rnd)
    for _ in range(120):
        p.dot(rnd.uniform(0, WIDTH), rnd.uniform(0, h), rnd.uniform(1.4, 4.4), '#FFFFFF', rnd.randint(120, 240))


def _blossom(p, x, y, r, color='#FFC9D8', heart='#E4688A'):
    for px, py, pr in _petals(x, y, r, 5, .5):
        p.dot(px, py, pr, color)
    p.dot(x, y, r * .24, heart)


def _sakura(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (60, 20, 50), .25), _mix(base, (255, 214, 226), .5), h)
    p.line(((1050, 26), (960, 40), (872, 22), (776, 44), (742, 38)), '#4B2E33', 255, 9)
    p.line(((960, 40), (912, 82)), '#4B2E33', 255, 5)
    p.line(((1050, 120), (1006, 132), (984, 172)), '#4B2E33', 255, 6)
    for x, y, r in ((752, 46, 17), (786, 38, 23), (828, 24, 17), (874, 30, 24), (914, 84, 20),
                    (930, 40, 18), (966, 46, 25), (1008, 30, 22), (1008, 134, 23), (984, 172, 19), (1034, 104, 17)):
        _blossom(p, x, y, r, rnd.choice(('#FFC9D8', '#FFDDE7', '#FFB7CB')))
    for _ in range(54):
        x, y, r, a = rnd.uniform(700, WIDTH), rnd.uniform(60, h), rnd.uniform(4, 9), rnd.uniform(0, pi)
        p.poly([(x + cos(a + t) * r * (1 if i % 2 else .55), y + sin(a + t) * r * (1 if i % 2 else .55))
                for i, t in enumerate((0, pi / 2, pi, 3 * pi / 2))], '#FFD3DF', rnd.randint(150, 240))


def _lantern(p, x, y, r):
    p.glow(x, y, r * 2.1, '#FF9A5C', 150)
    p.dot(x, y, r, '#E6533F', 255, r * 1.12)
    for share in (-.55, 0, .55):
        p.line(((x - r * (1 - abs(share) * .35), y + share * r), (x + r * (1 - abs(share) * .35), y + share * r)),
               '#B8352B', 200, 1.6)
    p.box(x - r * .45, y - r * 1.28, r * .9, r * .24, '#2B2323')
    p.box(x - r * .45, y + r * 1.04, r * .9, r * .24, '#2B2323')


def _festival(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (6, 8, 34), .7), _mix(base, (60, 40, 110), .3), h)
    for x, y, r, color in ((728, 170, 74, '#FFD25E'), (996, 186, 66, '#FF7FA0'), (880, 92, 54, '#7FE0E8')):
        for i in range(18):
            a = 2 * pi * i / 18
            p.line(((x + cos(a) * r * .3, y + sin(a) * r * .3), (x + cos(a) * r, y + sin(a) * r)), color, 170, 2.2)
            p.dot(x + cos(a) * r * 1.1, y + sin(a) * r * 1.1, 2.8, color)
    rope = [(x, 14 + 24 * sin(pi * (x - 740) / 310)) for x in range(740, 1060, 12)]
    p.line(rope, '#2B2323', 255, 3)
    for x, y in ((770, 48), (828, 58), (962, 58), (1014, 46)):
        _lantern(p, x, y, 20)
    _skyline(p, base, h, cx, cy, rnd, low=34, lit=.4)


def _maple(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (60, 24, 10), .3), _mix(base, (255, 190, 110), .55), h)
    p.glow(900, 40, 300, '#FFDFA0', 170)
    _hills(p, base, h, ((_mix(base, (214, 104, 48), .5), 92, 18), (_mix(base, (150, 58, 30), .6), 58, 14),
                        (_mix(base, (60, 26, 14), .6), 28, 8)), rnd)
    for _ in range(26):
        x = rnd.uniform(730, WIDTH)
        p.poly(_leaf(x, rnd.uniform(4, h - 40), rnd.uniform(10, 22), rnd.uniform(0, 2 * pi)),
               rnd.choice(('#E8663A', '#F2A03D', '#C93F2B', '#F6C453')), 235)


def _galaxy(p, base, h, cx, cy, rnd):
    p.sky(_mix(base, (6, 4, 30), .75), _mix(base, (70, 40, 130), .4), h)
    for i in range(16):
        p.glow(760 + i * 20, h * .86 - i * h * .052, 80, rnd.choice(('#8F7BFF', '#5FB6F0', '#E58CD0')), 62)
    for _ in range(190):
        x = rnd.uniform(0, WIDTH)
        p.dot(x, rnd.uniform(0, h - 24), rnd.uniform(.7, 2.3), '#FFFFFF', rnd.randint(90, 240))
    for x, y, r in ((716, 60, 13), (1004, 66, 17), (1010, 232, 11), (704, 214, 10)):
        p.poly(_star(x, y, r, 4, .3), GOLD)
    p.dot(cx, h - 22, 230, _mix(base, (160, 140, 255), .3), 255, 36)
    p.dot(cx, h - 26, 180, _mix(base, (190, 175, 255), .5), 255, 24)


SCENES = {'gift_background_stage': _stage, 'gift_background_night': _night, 'gift_background_honor': _honor,
          'bond_background_dawn': _dawn, 'bond_background_promise': _promise, 'background_ripple': _ripple,
          'background_window': _window, 'background_neon': _neon, 'winter_background': _snow,
          'spring_background': _sakura, 'summer_background': _festival, 'autumn_background': _maple,
          'star_background': _galaxy}


@lru_cache(maxsize=12)
def scene(name, color, height, cx=856, cy=None):
    """The hero scene at output size. Left of SAFE no channel is lighter than the plain hero, so text keeps its contrast."""
    cy = height / 2 if cy is None else cy
    plain = rgb(color)
    drawn = official(name)
    if drawn is not None:
        image = Image.new('RGB', drawn.size, plain)
        image.paste(drawn, (0, 0), drawn)
        image = image.resize((WIDTH, height), Image.LANCZOS)
    else:
        paper = _Paper(Image.new('RGB', (WIDTH * 2, height * 2), plain), 2)
        SCENES[name](paper, plain, height, cx, cy, Random(name))
        image = paper.image.resize((WIDTH, height), Image.LANCZOS)
    fade = Image.new('L', (WIDTH, 1))
    steps = [min(1, max(0, (x - SAFE) / 120)) for x in range(WIDTH)]
    fade.putdata([round(255 * t * t * (3 - 2 * t)) for t in steps])
    image = Image.composite(image, ImageChops.darker(image, Image.new('RGB', image.size, plain)),
                            fade.resize(image.size))
    _Paper(image, 1).glow(cx, cy, 164, tint_light(color), 235)
    return image


def tint_light(color):
    return '#%02X%02X%02X' % _mix(rgb(color), (255, 255, 255), .88)


def background(c, name, bottom, cx=856, cy=None):
    """Everything behind the portrait in a hero of this height: the equipped scene, or the original rings."""
    cy = bottom / 2 if cy is None else cy
    c.rect(0, 0, WIDTH, bottom, TEAL)
    if name in SCENES:
        c.image(0, 0, WIDTH, round(bottom), scene(name, tint(c.theme.palette, TEAL), round(bottom), cx, cy))
        return
    c.circle(cx, cy, 250, outline='#326F64', width=2)
    c.circle(cx, cy, 188, outline='#438379', width=2)
    c.circle(cx, cy, 138, MINT)


# ---- memory-card frames ---------------------------------------------------------------------------

def _diamond(c, x, y, sx, sy):
    c.ops.append(('polygon', ((x, y - 13), (x + 13, y), (x, y + 13), (x - 13, y)), '#D9A441'))
    c.ops.append(('polygon', ((x, y - 5), (x + 5, y), (x, y + 5), (x - 5, y)), '#FFF3D2'))


def _drum(c, x, y, sx, sy):
    c.circle(x, y, 18, '#3A2A28')
    c.circle(x, y, 15.5, '#D2453B')
    c.circle(x, y, 11, '#FFF6E6')


def _links(c, x, y, sx, sy):
    c.circle(x - 6, y, 12, outline='#D9573A', width=4)
    c.circle(x + 6, y, 12, outline='#E8A21A', width=4)


def _sticks(c, x, y, sx, sy):
    for way in (-1, 1):
        c.ops.append(('stroke', ((x - 12 * way, y + 13), (x + 11 * way, y - 11)), '#B9743A', 5))
        c.circle(x + 12 * way, y - 12, 4.5, '#D2453B')


def _note(c, x, y, sx, sy):
    c.ops.append(('stroke', ((x + 7, y + 10), (x + 7, y - 16), (x + 16, y - 9)), '#5A4B8C', 4))
    c.circle(x, y + 11, 8, '#5A4B8C')


def _flake(c, x, y, sx, sy):
    for i in range(3):
        a = pi * i / 3 + pi / 2
        dx, dy = cos(a) * 17, sin(a) * 17
        c.ops.append(('stroke', ((x - dx, y - dy), (x + dx, y + dy)), '#4C93C4', 3.4))
        for way in (-1, 1):
            tx, ty = x + dx * way * .62, y + dy * way * .62
            for turn in (-.75, .75):
                c.ops.append(('stroke', ((tx, ty), (tx + cos(a + turn) * 7 * way, ty + sin(a + turn) * 7 * way)),
                              '#4C93C4', 2.6))


def _flower(c, x, y, sx, sy):
    for px, py, pr in _petals(x, y, 18, 5, .5):
        c.circle(px, py, pr, '#F7A8BF')
    c.circle(x, y, 5, '#D8527A')


def _lamp(c, x, y, sx, sy):
    c.ops.append(('stroke', ((x, y - 18), (x, y - 14)), '#3A2A28', 3))
    c.rect(x - 14, y - 14, 28, 28, '#E6533F', 13)
    for step in (-6, 0, 6):
        c.rect(x - 13, y + step - 1, 26, 2, '#B8352B')
    c.rect(x - 7, y - 16, 14, 4, '#3A2A28', 2)
    c.rect(x - 7, y + 12, 14, 4, '#3A2A28', 2)


def _maple_leaf(c, x, y, sx, sy):
    c.ops.append(('polygon', tuple(_leaf(x, y, 18, sx * sy * .5)), '#D9562E'))


def _bright(c, x, y, sx, sy):
    c.ops.append(('polygon', tuple(_star(x, y, 18)), '#E2A62B'))


def _plain(c, x, y, sx, sy):
    c.circle(x, y, 6, TEAL)


# outer band, inner line, corner ornament
FRAMES = {
    'gift_frame_first': (MINT, TEAL, _plain), 'gift_frame_drum': ('#F6E3D3', '#A5382F', _drum),
    'bond_frame_together': ('#FBE6DF', '#D9573A', _links), 'frame_gold': ('#FBF0D6', '#D9A441', _diamond),
    'frame_sticks': ('#F3E4D2', '#B9743A', _sticks), 'frame_score': ('#ECE8F6', '#5A4B8C', _note),
    'winter_frame': ('#E1EFF9', '#4C93C4', _flake), 'spring_frame': ('#FDE8EE', '#E07A9A', _flower),
    'summer_frame': ('#E3E6F6', '#38478F', _lamp), 'autumn_frame': ('#FBEBD9', '#C5662F', _maple_leaf),
    'star_frame': ('#E9E4F8', '#6A55AE', _bright),
}
FRAME_ROOM = 48  # card content must start at least this far inside the box


def frame(c, box, name, fill=CARD):
    """Ornament a card. box is (left, top, right, bottom); an unknown or empty name changes nothing."""
    if name not in FRAMES:
        return
    x0, y0, x1, y1 = box
    band, line, corner = FRAMES[name]
    c.rect(x0, y0, x1 - x0, y1 - y0, None, 36, band, 12)
    c.rect(x0 + 16, y0 + 16, x1 - x0 - 32, y1 - y0 - 32, None, 22, line, 2)
    if name == 'frame_score':
        for step in (5, 10):
            c.rect(x0 + 60, y0 + 16 + step, x1 - x0 - 120, 1, '#C9C1E2')
            c.rect(x0 + 60, y1 - 17 - step, x1 - x0 - 120, 1, '#C9C1E2')
    for x, sx in ((x0 + 27, -1), (x1 - 27, 1)):
        for y, sy in ((y0 + 27, -1), (y1 - 27, 1)):
            c.circle(x, y, 21, fill)
            corner(c, x, y, sx, sy)


# ---- portrait -------------------------------------------------------------------------------------
# Coordinates are those of the 160 x 260 base drawing.
INK, SKIN, BLUSH = '#241C22', '#FDF1E2', '#F4A79B'
EYES = ((80.4, 75.2), (112.2, 76))


def _fringe(p, x):
    """Redraw the fringe over a covered eye: its hair and the outline below it."""
    edge = ((70.6, 63), (75, 64.6), (80, 66.4), (88.6, 68.6)) if x < 96 else ((103, 68.4), (110, 66.4), (116, 64.4), (121, 62.4))
    p.poly((*edge, (edge[-1][0], 60), (edge[0][0], 60)), '#2B4A5C')
    p.line(edge, INK, 255, 1.3)


def _lids(p, centers=EYES):
    """Cover the open eyes with skin, up to the fringe."""
    for x, y in centers:
        p.poly(((x - 9.2, y - 10.6), (x + 8.6, y - 10.6), (x + 9, y + 4), (x + 5, y + 10), (x - 5, y + 10),
                (x - 9.4, y + 4)), SKIN)
        _fringe(p, x)


def _closed(p, x, y, *, up=True):
    if up:
        p.arc(x, y + 5, 7.4, 8, 200, 340, INK, 2.2)
    else:
        p.arc(x, y - 3, 7.4, 6.6, 20, 160, INK, 2.2)


def _mouth(p, kind):
    p.box(90.4, 89.6, 11, 6, SKIN)
    x, y = 95.8, 91.4
    if kind == 'open':
        p.draw.pieslice([v * p.unit for v in (x - 5, y - 5.6, x + 5, y + 5.4)], 0, 180, fill=p.ink('#8E2F33'))
        p.dot(x, y + 3.6, 2.6, '#E9796F', 255, 1.4)
        p.line(((x - 5, y), (x + 5, y)), INK, 255, 1.2)
    elif kind == 'smile':
        p.arc(x, y - 2.6, 5, 4.8, 25, 155, INK, 1.5)
    elif kind == 'smirk':
        p.arc(x + 1, y - 3.4, 5.4, 5, 15, 120, INK, 1.6)
    elif kind == 'firm':
        p.line(((x - 3.6, y + .6), (x + 3.6, y + .6)), INK, 255, 1.7)


def _blush(p, alpha=120):
    for x in (76.4, 116.2):
        p.dot(x, 87.2, 4.6, BLUSH, alpha, 2.4)


def _face_wink(p):
    _lids(p, EYES[1:])
    _closed(p, *EYES[1], up=False)
    _mouth(p, 'open')
    _blush(p)


def _face_smile(p):
    _lids(p)
    for eye in EYES:
        _closed(p, *eye)
    _mouth(p, 'smile')
    _blush(p)


def _face_flower(p):
    _lids(p)
    for eye in EYES:
        _closed(p, *eye)
    _mouth(p, 'open')
    _blush(p, 220)


def _face_calm(p):
    _lids(p)
    for x, y in EYES:
        _closed(p, x, y, up=False)
        for step in (-4.6, 0, 4.6):
            p.line(((x + step, y + 3.4 - abs(step) * .25), (x + step * 1.25, y + 6 - abs(step) * .25)), INK, 255, 1.1)
    _mouth(p, 'smile')
    _blush(p, 70)


def _face_focus(p):
    for (x, y), way in zip(EYES, (1, -1)):
        p.line(((x - 8.4 * way, y - 14.6), (x + 7.4 * way, y - 10)), INK, 255, 2.6)
    _mouth(p, 'firm')


def _face_sparkle(p):
    for x, y in EYES:
        p.poly(_star(x - 1.6, y - 1, 5.4, 4, .34), '#FFFFFF')
        p.dot(x + 3.6, y + 4.6, 1.7, '#FFFFFF')
        p.dot(x - 4, y + 5.4, 1, '#BDF2E4')
    _mouth(p, 'open')
    _blush(p, 150)


def _face_proud(p):
    for x, y in EYES:  # lowered upper lids
        p.poly(((x - 9.2, y - 10.6), (x + 8.8, y - 10.6), (x + 8.8, y - 3), (x - 9.2, y - 3)), SKIN)
        _fringe(p, x)
        p.arc(x, y + 1.6, 8.8, 6, 205, 335, INK, 2.2)
    _mouth(p, 'smirk')
    _blush(p, 90)


EXPRESSIONS = {'gift_expression_wink': _face_wink, 'bond_expression_smile': _face_smile,
               'expression_focus': _face_focus, 'expression_sparkle': _face_sparkle,
               'expression_proud': _face_proud, 'spring_expression': _face_flower, 'autumn_expression': _face_calm}


def _bow(p, x, y, r, color, shade):
    for way in (-1, 1):
        p.poly(((x, y), (x + way * r * 1.25, y - r * .8), (x + way * r * 1.25, y + r * .8)), INK)
        p.poly(((x + way, y), (x + way * (r * 1.25 - 1.2), y - r * .8 + 1.8), (x + way * (r * 1.25 - 1.2), y + r * .8 - 1.8)),
               color)
        p.line(((x + way * r * .35, y), (x + way * r * .85, y)), shade, 255, 1)
    p.dot(x, y, r * .36, INK)
    p.dot(x, y, r * .36 - 1, shade)


def _wear_ribbon(p):
    _bow(p, 63, 34, 10, '#E2574A', '#B63A33')


def _wear_glasses(p):
    for x, y in EYES:
        p.ring(x, y + 1, 11.6, '#5B3A22', 255, 2)
    (ax, ay), (bx, by) = EYES
    p.line(((ax + 11, ay - 1), (96, ay - 3), (bx - 11, by - 1)), '#5B3A22', 255, 2)


def _band(p, color, stripe):
    top, bottom = [], []
    for i in range(13):
        x = 62.5 + i * 5.55
        bend = ((i - 6) / 6) ** 2
        top.append((x, 50.5 + bend * 4.5))
        bottom.append((x, 58 + bend * 4))
    p.poly(top + bottom[::-1], color)
    p.line(top, INK, 255, 1.3)
    p.line(bottom, INK, 255, 1.3)
    p.line([(x, (y + z) / 2) for (x, y), (_, z) in zip(top, bottom)], stripe, 255, 2)


def _wear_headband(p):
    _band(p, '#FFFFFF', RED)
    p.dot(96, 54.6, 4.4, RED)
    for tail in (((60, 57), (50, 66), (54, 69), (63, 60)), ((60, 58), (55, 73), (60, 74), (64, 60))):
        p.poly(tail, INK)
        p.poly([(x + (57 - x) * .16, y + (65 - y) * .16) for x, y in tail], '#FFFFFF')


def _wear_scarf(p):
    p.poly(((78, 98), (114, 98), (119, 106), (112, 114), (80, 114), (73, 106)), INK)
    p.poly(((79, 99.4), (113, 99.4), (117.2, 106), (111, 112.6), (81, 112.6), (74.8, 106)), RED)
    p.poly(((82, 110), (96, 112), (92, 143), (79, 141)), INK)
    p.poly(((83.2, 111.4), (94.6, 113), (91, 141.6), (80.4, 140)), RED)
    for x in range(78, 116, 5):
        p.line(((x, 100.6), (x - 2, 111.6)), '#A9322C', 255, 1)
    for y in (131, 135.4):
        p.line(((81.6, y), (91.8, y + 1.2)), '#FBE9D2', 255, 1.8)
    for x in range(81, 92, 3):
        p.line(((x, 141), (x - .6, 145.4)), RED, 255, 1.4)


def _wear_medal(p):
    p.poly(((66, 122), (76, 122), (73, 134), (69, 134)), '#D9573A')
    p.dot(71, 137, 6, INK)
    p.dot(71, 137, 5, GOLD)
    p.poly(_star(71, 137, 3.4), '#B7791C')


def _wear_star(p):
    p.poly(_star(66, 36, 12), INK)
    p.poly(_star(66, 36, 10), GOLD)
    p.poly(_star(66, 36, 5), '#FFF1C9')


def _wear_happi(p):
    _wear_headband(p)
    for x in (78, 111.5):  # white crest rings on the coat
        p.ring(x, 152, 4, '#FFFFFF', 235, 1.3)
        p.dot(x, 152, 1.6, '#FFFFFF', 235)


def _wear_none(p):
    pass


# coat, coat trim, bow; None keeps the original colour. Then the pieces drawn on top.
OUTFITS = {
    'gift_outfit_ribbon': (None, None, '#E2574A', _wear_ribbon),
    'bond_outfit_memorial': ('#FBF1DA', '#D9A441', '#D9573A', _wear_medal),
    'outfit_glasses': (None, None, None, _wear_glasses),
    'outfit_headband': (None, RED, RED, _wear_headband),
    'outfit_workwear': ('#59656B', '#3FC9A5', '#F2C766', _wear_none),
    'winter_outfit': ('#CFE4F3', '#3F78B5', None, _wear_scarf),
    'summer_outfit': ('#3A4C9B', RED, '#FFFFFF', _wear_happi),
    'star_outfit': ('#54418F', GOLD, GOLD, _wear_star),
}


def _dye(image, coat, trim, bow):
    """Recolour the coat, its trim and the bow, keeping the line work and shading."""
    pixels = image.load()
    coat, bow = coat and rgb(coat), bow and rgb(bow)
    cloth, edge = coat or (255, 255, 255), rgb(trim or '#22B5C4')
    for y in range(97, 204):
        for x in range(34, 142):
            r, g, b, a = pixels[x, y]
            high, low = max(r, g, b), min(r, g, b)
            if not a:
                continue
            target = None
            keep = (52 <= x < 68 and 151 <= y <= 168 or 70 < x < 74 and 151 < y < 160  # tools in the pocket
                    or 91 < x < 104 and 112 < y < 137 or 83 < x < 105 and (y < 104 or y > 170))  # hand, collar, skirt
            if high - low < 16 and high > 70:
                target = None if keep else coat
            elif b > r + 15 and g > r + 12 and b >= g - 5 and high > 110:
                # Cyan trim, blending into the coat along its soft edges.
                target, high = _mix(cloth, edge, min(1, (b - r) / 140)), min(255, high * (1 + .25 * min(1, (b - r) / 140)))
            elif b > r + 12 and b > g + 8 and high > 140 and x < 125 and y < 118:
                target, high = bow, min(255, high * 1.02)
            if target:
                pixels[x, y] = (*(round(value * high / 255) for value in target), a)


@lru_cache(maxsize=12)
def _dressed(expression, outfit, revision):
    drawn = official(f'portrait.{expression or "base"}.{outfit or "base"}')
    if drawn is None:
        coat, trim, bow, wear = OUTFITS.get(outfit, (None, None, None, _wear_none))
        plain = base().copy()
        if coat or trim or bow:
            _dye(plain, coat, trim, bow)
        drawn = plain.resize((SIZE[0] * UNIT, SIZE[1] * UNIT), Image.LANCZOS)
        for put_on in (EXPRESSIONS.get(expression, _wear_none), wear):
            if put_on is not _wear_none:
                layer = _Paper(Image.new('RGBA', (drawn.width * 2, drawn.height * 2)), UNIT * 2)
                put_on(layer)
                drawn.alpha_composite(layer.image.resize(drawn.size, Image.LANCZOS))
    drawn.info['unit'] = drawn.width / SIZE[0]
    return drawn


def portrait(expression='', outfit=''):
    """Makina with this expression and outfit, or None when the base drawing is unavailable."""
    plain = base()
    if plain is None or (expression not in EXPRESSIONS and outfit not in OUTFITS):
        return plain
    return _dressed(expression, outfit, _revision(ASSETS / 'makina.png'))


def dress(source, look):
    """The canvas draws every undressed portrait through here, so all pages show the same Makina."""
    return portrait(look.expression, look.outfit) if source is not None and source is base() else source


MANIFEST = {**{name: (1040, 520) for name in SCENES},
            **{f'portrait.{face or "base"}.{wear or "base"}': (640, 1040)
               for face in ('', *EXPRESSIONS) for wear in ('', *OUTFITS) if face or wear}}
