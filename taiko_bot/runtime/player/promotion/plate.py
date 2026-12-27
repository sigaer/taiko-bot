"""Text and nameplate layers for the 1920 × 1080 promotion screen."""
from math import ceil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..center.font_fallback import draw_text, text_bbox

INK = "#211c24"
SCALE = 3


def png(path: Path) -> Image.Image:
    with Image.open(path) as source:
        return source.convert("RGBA")


def stamp(stage, font_path, text, center, size, width, stroke):
    """Render once at high resolution, then fit the actual ink inside its slot."""
    if not text:
        return
    font = ImageFont.truetype(str(font_path), size * SCALE)
    margin = stroke * SCALE + 2
    measure = ImageDraw.Draw(stage)
    x0, y0, x1, y1 = text_bbox(measure, text, font)
    tile = Image.new("RGBA", (ceil(x1 - x0) + margin * 2, ceil(y1 - y0) + margin * 2))
    draw_text(ImageDraw.Draw(tile), (margin - x0, margin - y0), text, font,
              "#ffffff", stroke_fill=INK, stroke_width=stroke * SCALE)
    bounds = tile.getbbox()
    if not bounds:
        return
    tile = tile.crop(bounds)
    w = min(width, max(1, round(tile.width / SCALE)))
    h = min(size + 2 * stroke, max(1, round(tile.height / SCALE)))
    x, y = center
    stage.alpha_composite(tile.resize((w, h), Image.Resampling.LANCZOS), (x - w // 2, y - h // 2))


def label(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join(value[:limit].split())


def _plate_path(assets, raw):
    directory = assets / "name_plate"
    value = str(raw)
    if value.isascii() and value.isdecimal() and len(value) <= 4:
        path = directory / f"name_plate_{int(value)}.png"
        if path.is_file():
            return path
    return directory / "name_plate_0.png"


def draw_plate(stage, assets, parts, font, profile, grade, mark):
    costume = profile.get("gameCostume") or {}
    name = label(costume.get("mydon_name"), 24) or label(profile.get("mydon_name"), 24)
    if not name:
        raise ValueError("Missing player name")
    title = label(costume.get("title"), 48)
    show = costume.get("is_disp_dan_on") not in (False, 0, "0")
    plate = png(_plate_path(assets, costume.get("titleplate_id")))
    # Three times the final resolution keeps the thin nameplate curves smooth.
    base = Image.new("RGBA", (360 * SCALE, 144 * SCALE))
    draw = ImageDraw.Draw(base)

    def box(*coords):
        return tuple(value * SCALE for value in coords)

    draw.rounded_rectangle(box(18, 40, 342, 108), radius=34*SCALE, fill="white", outline=INK, width=4*SCALE)
    draw.rectangle(box(52, 72, 340, 75), fill=INK)
    if show:
        draw.rectangle(box(66, 74, 153, 106), fill=INK)
        badge = png(assets / "name_plate_dani" / f"name_plate_dani_{grade:02}_{mark:02}.png")
        base.alpha_composite(badge.resize(box(77, 32), Image.Resampling.LANCZOS), box(80, 74))
    # Bottom 45 pixels belong to the source plate's own nickname row.
    h = 32 + round((plate.height - 90) * 320 / plate.width)
    upper = plate.crop((0, 0, plate.width, plate.height - 45))
    base.alpha_composite(upper.resize(box(320, h), Image.Resampling.LANCZOS), box(20, 74-h))
    red = png(parts / "plate_red.png")
    base.alpha_composite(red.resize(box(88, 88), Image.Resampling.LANCZOS), box(8, 30))
    draw.ellipse(box(18, 40, 86, 108), outline=INK, width=4*SCALE)
    stage.alpha_composite(base.resize((360, 144), Image.Resampling.LANCZOS), (780, 886))
    decorated = plate.height > 90
    stamp(stage, font, title, (966 if decorated else 985, 944), 19, 184 if decorated else 222, 2)
    stamp(stage, font, name, (1018 if show else 987, 976), 22, 147 if show else 222, 2)
    stamp(stage, font, "玩家1", (832, 960), 20, 55, 2)
