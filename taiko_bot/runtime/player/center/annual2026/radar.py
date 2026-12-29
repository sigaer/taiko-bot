"""Transparent chart attributes, in the same axis order as the score detail card."""
from math import cos, isfinite, pi, sin

from PIL import Image, ImageDraw, ImageFont
from taiko_application.score.drawinfo import RAW_DIM_KEYS, RAW_DIM_VALUE_ALIASES

from taiko_bot.public_catalog_cache import rating_resources
from taiko_bot.runtime.paths import root
from ..taikob_v2_data import V2DataSourceError, load_v2_snapshot

V2_LABELS = ("体力", "手速", "爆发", "节奏", "复合")


def attributes(song_no, level):
    key = song_no, level
    chart = rating_resources(root() / "songs/rating_structured_with_ids.json")[1].get(key) or {}
    v1 = [next((chart[k] for k in RAW_DIM_VALUE_ALIASES[label] if chart.get(k) is not None), None)
          for label in RAW_DIM_KEYS]
    try:
        v2 = load_v2_snapshot().song_map.get(key) if level in (3, 4, 5) else None
    except (OSError, V2DataSourceError):
        v2 = None
    return v1, [v2.stamina, v2.handspeed, v2.burst, v2.rhythm, v2.complex] if v2 else None


def _radar(labels, raw, limit, color, font):
    scale = 3
    width, height = 348, 220
    layer = Image.new("RGBA", (width * scale, height * scale))
    draw = ImageDraw.Draw(layer)
    cx, cy = layer.width // 2, layer.height // 2
    ink = "#243e55"
    try:
        values = [float(v) for v in raw or ()]
    except (TypeError, ValueError):
        values = []
    if len(values) != len(labels) or not all(map(isfinite, values)):
        draw.text((cx, cy), "暂无谱面数据", font=font, anchor="mm", fill=ink)
        return layer.resize((width, height), Image.Resampling.LANCZOS)

    angles = [2 * pi * i / len(labels) for i in range(len(labels))]
    radius = 79 * scale
    # A pentagon has no bottom vertex. Center its visible bounds in the slot.
    cy += round(radius * (1 + min(cos(a) for a in angles)) / 2)

    def point(a, fraction):
        return round(cx + radius * sin(a) * fraction), round(cy - radius * cos(a) * fraction)

    grid = (50, 101, 126, 105)
    for step in range(1, 6):
        ring = [point(a, step / 5) for a in angles]
        draw.line(ring + ring[:1], grid, scale)
    for a, label in zip(angles, labels):
        x, y = point(a, 1)
        draw.line([(cx, cy), (x, y)], grid, scale)
        side = 0 if abs(x - cx) < scale else (1 if x > cx else -1)
        dx = side * 9 * scale
        dy = 0 if side else (18 * scale if y > cy else -18 * scale)
        draw.text((x + dx, y + dy), label, fill=ink, font=font,
                  anchor={-1: "rm", 0: "mm", 1: "lm"}[side])

    shape = [point(a, max(0, min(1, v / limit))) for a, v in zip(angles, values)]
    fill = Image.new("RGBA", layer.size)
    ImageDraw.Draw(fill).polygon(shape, fill=(*color, 65))
    layer.alpha_composite(fill)
    draw.line(shape + shape[:1], color, 2 * scale, joint="curve")
    for p in shape:
        draw.ellipse((p[0]-9, p[1]-9, p[0]+9, p[1]+9), color)
    return layer.resize((width, height), Image.Resampling.LANCZOS)


def draw_radars(page, song_no, level):
    v1, v2 = attributes(song_no, level)
    font = ImageFont.truetype("/usr/share/fonts/NotoSansCJKSC-Black.ttf", 17 * 3)
    page.alpha_composite(_radar(RAW_DIM_KEYS, v1, 100, (41, 93, 167), font), (219, 516))
    page.alpha_composite(_radar(V2_LABELS, v2, 15.5, (14, 126, 123), font), (611, 516))
