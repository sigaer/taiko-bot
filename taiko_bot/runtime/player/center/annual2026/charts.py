"""Player charts on the transparent graph areas of pages seven and eight."""
from math import ceil, cos, floor, pi, sin

from PIL import Image, ImageDraw

from ..b30_support.taikob_v2 import V2_DIM_COLUMNS as DIMS, V2_TREND_COLORS as COLORS
from .layout import LANCZOS, _field, linked_page

INK = "#18385e"
GRID = (67, 112, 153, 110)
TAKEOFF = "e288ef060bae92e559c2f9f2.png"


def _dot(draw, point, radius, fill):
    x, y = point
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)


def trend_page(assets, trend, font):
    page = linked_page(assets, 7, TAKEOFF)
    _field(page, "六维走势（Top20 均值，按天）", font, (196, 200, 780, 28), centered=True, fill=INK)
    # Draw only the six dimensions, using the same change-point spacing as taikotrend.
    values = [row[key] for _, row in trend for key in DIMS]
    low, high = floor((min(values) - .15) * 5) / 5, ceil((max(values) + .15) * 5) / 5
    low, high = max(0, low), max(max(values), min(15.5, high))
    layer = Image.new("RGBA", (2400, 1200))
    draw = ImageDraw.Draw(layer)
    n = len(trend)

    def x(i):
        return round(48 + 2304 * i / (n - 1)) if n > 1 else 1200

    for tick in range(6):
        y = 30 + 228 * tick
        draw.line((0, y, 2400, y), GRID, 3)
        label = f"{high - (high - low) * tick / 5:.2f}"
        _field(page, label, font, (150, 256 + y // 3, 65, 17), centered=True, fill=INK)
    ticks = min(8, n)
    for k in range(ticks):
        i = round(k * (n - 1) / max(1, ticks - 1))
        draw.line((x(i), 30, x(i), 1170), GRID, 2)
        _field(page, trend[i][0].strftime("%m-%d"), font,
               (184 + x(i) // 3, 679, 80, 17), centered=True, fill=INK)
    for axis, key in enumerate(DIMS):
        # A single date has no connecting lines. Separate equal-valued dots.
        offset = (2 * axis - 5) * 21 if n == 1 else 0
        points = [(x(i) + offset, round(30 + 1140 * (high - row[key]) / (high - low)))
                  for i, (_, row) in enumerate(trend)]
        draw.line(points, COLORS[key], 8, joint="curve")
        for point in points:
            _dot(draw, point, 12 if n <= 100 else 7, COLORS[key])
    page.alpha_composite(layer.resize((800, 400), LANCZOS), (224, 265))

    legend = ImageDraw.Draw(page)
    for i, key in enumerate(DIMS):
        x0, y0 = 244 + 277 * (i // 2), 738 + 38 * (i % 2)
        legend.line((x0, y0, x0 + 54, y0), COLORS[key], 4)
        _dot(legend, (x0 + 27, y0), 6, COLORS[key])
        if n == 1:
            _field(page, f"{trend[0][1][key]:.2f}", font, (x0 + 135, y0 - 10, 74, 20), fill=INK)
        _field(page, key, font, (x0 + 70, y0 - 11, 60, 22), fill=INK)
    return page


def ability_page(assets, dimensions, font, chinese):
    page = linked_page(assets, 8, "wec.html")
    layer = Image.new("RGBA", (1500, 1500))
    draw = ImageDraw.Draw(layer)
    values = [dimensions[key] for key in DIMS]
    low = max(0, floor(min(values)) - 1)
    high = max(max(values), min(15.5, ceil(max(values)) + .2))

    # Keep the six axes and their numeric labels readable even for a narrow profile.
    def point(i, radius):
        angle = pi * i / 3
        return round(750 + radius * cos(angle)), round(750 - radius * sin(angle))

    for radius in range(114, 685, 114):
        draw.ellipse((750-radius, 750-radius, 750+radius, 750+radius), outline=GRID, width=3)
    vertices = []
    for i, value in enumerate(values):
        draw.line(((750, 750), point(i, 684)), GRID, 3)
        vertices.append(point(i, 684 * (value - low) / (high - low)))
    poly = Image.new("RGBA", layer.size)
    ImageDraw.Draw(poly).polygon(vertices, (39, 129, 206, 68))
    layer.alpha_composite(poly)
    draw.line(vertices + vertices[:1], "#146fb3", 11, joint="curve")
    for v in vertices:
        _dot(draw, v, 16, "#146fb3")
        _dot(draw, v, 7, "white")
    page.alpha_composite(layer.resize((500, 500), LANCZOS), (345, 218))
    for i, key in enumerate(DIMS):
        x, y = point(i, 870)
        cx, cy = 345 + x // 3, 218 + y // 3
        _field(page, key, font, (cx-62, cy-25, 124, 23), centered=True, fill=INK)
        _field(page, f"{values[i]:.2f}", font, (cx-62, cy+6, 124, 21), centered=True, fill="#115b9d")

    leaders = [key for key in DIMS if dimensions[key] == max(values)]
    strongest = "六维并列" if len(leaders) == len(DIMS) else "、".join(leaders)
    _field(page, "最擅长的维度", chinese, (1150, 411, 334, 30), centered=True, fill="black")
    _field(page, strongest, chinese, (1150, 458, 334, 37), centered=True, fill="#2367ce")
    return page
