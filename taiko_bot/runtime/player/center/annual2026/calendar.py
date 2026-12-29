"""Page six: Monday-first dot calendars on the original ticket texture."""
from calendar import monthrange

from PIL import Image, ImageDraw

from .favorite import START
from .layout import LANCZOS, _field, paste_qr, qr_code


QR_TEXT = "感谢Rating组365天日日夜夜的无私奉献\nhttps://net.ourtaiko.org/"
SCALE = 4


def _month_grid(year, month, plays, peak):
    first, length = monthrange(year, month)
    tile = Image.new("RGBA", (140 * SCALE, 120 * SCALE))
    draw = ImageDraw.Draw(tile)
    for day in range(1, length + 1):
        row, col = divmod(first + day - 1, 7)
        x, y = (10 + col * 20) * SCALE, (10 + row * 20) * SCALE
        count = plays.get(f"{year}-{month:02d}-{day:02d}", 0)
        radius, color = 5, "#9ec7ed"
        if count:
            intensity = count / peak
            radius = 6 + intensity * 2
            color = (round(49 - 34 * intensity), round(146 - 75 * intensity), round(255 - 55 * intensity))
        r = round(radius * SCALE)
        draw.ellipse((x - r, y - r, x + r - 1, y + r - 1), fill=color)
    return tile.resize((140, 120), LANCZOS)


def calendar_page(assets, calendar, digits, chinese):
    with Image.open(assets / "taiko2026/calendar.png") as template:
        page = template.convert("RGBA")

    plays = {day["date"]: day["playCount"] for day in calendar["days"]}
    for month in range(1, 13):
        row, col = divmod(month - 1, 4)
        x, y = 218 + col * 212, 201 + row * 176
        _field(page, f"{month}月", digits, (x, y, 140, 24), centered=True, fill="#204c82")
        grid = _month_grid(START.year, month, plays, calendar["maxPlayCount"])
        page.alpha_composite(grid, (x, y + 31))

    summary = f"有{calendar['activeDays']}天留下了鼓声，最长连续敲响了{calendar['longestStreak']}天"
    _field(page, summary, chinese, (188, 744, 836, 34), centered=True, fill="black")
    paste_qr(page, qr_code(QR_TEXT))
    return page
