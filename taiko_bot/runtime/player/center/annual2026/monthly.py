"""Page five: monthly flights and the peak month's seasonal dragon."""
from PIL import Image, ImageDraw, ImageFont

from taiko_bot.offline.annual_summary.aggregates import song_name
from taiko_bot.public_catalog_cache import song_index
from taiko_bot.runtime.paths import root
from .artwork import cover_image
from .layout import LANCZOS, _field, fitted_label, paste_qr, qr_code


COVER_Y = 721
MONTHS = ("壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖", "拾", "拾壹", "拾贰")
# Winter (Dec–Feb), spring, summer and autumn, in the same ID space as Viewer covers.
DRAGONS = ((150, ""), (178, ""), (221, "夏龙曲绘：Bug_Shama"), (519, ""))


def dragon_details(assets, month):
    sid, credit = DRAGONS[month % 12 // 3]
    if (assets / "cover" / f"{sid}.png").is_file():
        return f"https://static.sakura-bot.cn/cover/{sid}.png", credit
    return "画师还没画完", ""


def flight_plan(months):
    peak = max(range(12), key=lambda i: months[i].plays)
    points = []
    for i, month in enumerate(months):
        y = 474 - round(240 * month.plays / months[peak].plays) if month.plays else COVER_Y
        points.append((174 + 78 * i, y))
    return peak + 1, points


def _route(page, points):
    # Ease between adjacent planes without overshooting the peaks. Draw at 3x for AA.
    height_px = max(y for _, y in points) - 210 + 10
    line = Image.new("RGBA", (2700, 3 * height_px))
    draw = ImageDraw.Draw(line)
    for (x, y), (right, end) in zip(points, points[1:]):
        path = []
        for step in range(81):
            t = step / 80
            height = y + (end - y) * t * t * (3 - 2 * t)
            path.append((round(3 * (x - 160 + t * (right - x))), round(3 * (height - 210))))
        draw.line(path, fill="#73d4ef", width=6)
    page.alpha_composite(line.resize((900, height_px), LANCZOS), (160, 210))


def _song(page, assets, x, y, title, sid, font, ring, mask):
    # Keep the entire upright text inside the cloud before rotating it bottom-to-top.
    width = 656 - y
    label = Image.new("RGBA", (width, 32))
    fitted_label(label, f"《{title}》", font, (0, 0, width, 32), line_height=16,
                 centered=True, fill="#214877")
    page.alpha_composite(label.transpose(Image.Transpose.ROTATE_90), (x - 16, 22 + y))
    page.alpha_composite(ring, (x - ring.width // 2, COVER_Y - ring.height // 2))
    art = cover_image(assets, sid, mask.width)
    page.paste(art, (x - mask.width // 2, COVER_Y - mask.height // 2), mask)


def monthly_page(assets, months, chinese):
    layers = assets / "taiko2026"

    def load(name):
        with Image.open(layers / f"{name}.png") as source:
            return source.convert("RGBA")

    page, plane, trail = load("monthly"), load("plane"), load("cloud-trail-long")
    ring, mask, circle = load("cover-ring"), load("cover-mask").getchannel("A"), load("month-circle")
    small = ImageFont.truetype("/usr/share/fonts/SourceHanSansCN-Medium.otf", 72)
    catalog = song_index(root() / "songs/song_data.json")
    peak, points = flight_plan(months)
    _route(page, points)
    for i, (x, y) in enumerate(points):
        if months[i].plays:
            cloud = trail.resize((trail.width, 692 - y - 9), LANCZOS)
            page.alpha_composite(cloud, (x - trail.width // 2, y + 9))
        page.alpha_composite(plane, (x - plane.width // 2, y - plane.height // 2))
        page.alpha_composite(circle, (x - circle.width // 2, 769 - circle.height // 2))
        _field(page, f"{i + 1}月", small, (x - 16, 762, 32, 14), centered=True, fill="#316ae4")
        sid = months[i].song_no
        if sid is not None:
            _song(page, assets, x, y, song_name(sid, catalog), sid, small, ring, mask)

    _field(page, MONTHS[peak - 1] + "月", chinese, (1200, 371, 244, 50), centered=True, fill="#2372f5")
    payload, credit = dragon_details(assets, peak)
    if credit:
        _field(page, credit, small, (1142, 544, 346, 23), centered=True, fill="#214877")
    paste_qr(page, qr_code(payload))
    return page
