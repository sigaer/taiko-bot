"""Annual share grid adapted to the last boarding pass."""
from PIL import Image, ImageDraw, ImageOps

from taiko_bot.dan_grades import DAN_GRADE_NAMES
from taiko_bot.offline.annual_summary.aggregates import song_name
from taiko_bot.public_catalog_cache import song_index
from taiko_bot.runtime.paths import root
from .artwork import cover_image
from .fields import grade_and_mark
from .layout import LANCZOS, _field, fitted_label, linked_page

INK = "#102846"
BLUE = "#225da0"
EMPTY = "暂无记录"


def _stats(data, activity):
    final = activity.finale
    grade, _ = grade_and_mark(data)
    coordinate = DAN_GRADE_NAMES.get(grade, "")
    if final.rating:
        coordinate = f"{coordinate} · {final.rating:.2f}" if coordinate else f"{final.rating:.2f}"
    hour = final.hour
    return (
        ("活跃时段", f"{hour:02d}–{hour+1:02d}" if hour is not None else "—"),
        ("鼓众坐标", coordinate or "—"),
        ("游玩记录", f"{final.overview['playCount']:,}"),
        ("陪伴天数", f"{activity.calendar['activeDays']}天" if activity.calendar else "—"),
        ("鼓点记录", f"{final.overview['uniqueSongs']:,}"),
        ("已经通关", f"{final.overview['currentClearCharts']:,}"),
    )


def poster_page(assets, data, ticket, activity, dress, font, chinese):
    page = linked_page(assets, 9, "community.html")
    catalog = song_index(root() / "songs/song_data.json")
    final = activity.finale
    # The Viewer background includes an extra white stats strip. The ticket has its own stub.
    with Image.open(assets / "taiko2026/square.png") as src:
        grid = src.convert("RGBA").crop((0, 0, 362, 417)).resize((688, 594), LANCZOS)
    mask = Image.new("L", grid.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 687, 593), 24, fill=255)
    page.paste(grid, (253, 199), mask)
    speed = final.pound.get("speed")
    score = final.high_score or {}
    speed_song = (final.pound.get("topSong") or {}).get("songNo") if speed is not None else None
    cells = (
        ("年度歌曲", song_name(activity.favorite.song_no, catalog), activity.favorite.song_no),
        ("最高秒速", f"{speed:.2f} 打/秒" if speed is not None else EMPTY, speed_song),
        ("称号授予", final.title, None),
        ("年度高分", f"{score['highScore']:,}" if score else EMPTY, score.get("songNo")),
    )
    for i, (label, value, sid) in enumerate(cells):
        x = 425 + (i % 2) * 344
        y = 221 if i < 2 else 713
        _field(page, label, chinese, (x-154, y, 308, 30), centered=True, fill=INK)
        if i == 0:
            fitted_label(page, value, font, (x-154, y+31, 308, 38), line_height=22,
                         centered=True, fill=BLUE)
        else:
            _field(page, value, font, (x-154, y+39, 308, 22), centered=True, fill=BLUE)
        if i == 2:
            don = ImageOps.contain(dress, (215, 150), LANCZOS)
            page.alpha_composite(don, (x - don.width // 2, 593 - don.height // 2))
            _field(page, ticket.name, font, (x-132, 677, 264, 18), centered=True, fill=INK)
        elif sid:
            center = 391 if i < 2 else 606
            if i == 0 or (assets / "cover" / f"{sid}.png").is_file():
                page.alpha_composite(cover_image(assets, sid, 184), (x-92, center-92))
            else:
                fitted_label(page, song_name(sid, catalog), font, (x-142, center-32, 284, 64),
                             line_height=24, centered=True, fill=BLUE)
        else:
            _field(page, "—", font, (x-42, 376 if i < 2 else 591, 84, 30), centered=True, fill=BLUE)

    for i, (label, value) in enumerate(_stats(data, activity)):
        x, y = 1142 + 181 * (i % 2), 229 + 132 * (i // 2)
        _field(page, label, chinese, (x, y, 165, 25), centered=True, fill=INK)
        _field(page, value, font, (x, y+39, 165, 24), centered=True, fill=BLUE)
    return page
