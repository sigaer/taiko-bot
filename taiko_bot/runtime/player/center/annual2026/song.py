"""Annual song card and the two-line plain text QR on page three."""
from PIL import Image, ImageDraw, ImageOps

from taiko_bot.public_catalog_cache import song_index
from taiko_bot.runtime.paths import root
from ..display_support.font_fallback import text_length
from .artwork import cover_image
from .favorite import details, duration_seconds
from .layout import LANCZOS, _field, paste_qr, qr_code
from .radar import draw_radars

QR_TEXT = '"听说有人打到了110万..."\n"是真的吗？"'

TITLE_BOX = (566, 242, 391, 43)


def _single_line_title(page, title, font):
    text = " ".join(title.split())
    draw = ImageDraw.Draw(page)
    # _field renders at double resolution before fitting the ink to the ticket.
    width = TITLE_BOX[2] * 2
    if text_length(draw, text, font) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_length(draw, text[:mid].rstrip() + "…", font) <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def song_page(assets, favorite, digits, chinese):
    sid, level = favorite.song_no, favorite.level
    song = song_index(root() / "songs/song_data.json").get(sid, {})
    title = song.get("song_name") or song.get("song_name_jp") or f"ID {sid}"
    with Image.open(assets / "taiko2026/song.png") as template:
        page = template.convert("RGBA")

    page.alpha_composite(cover_image(assets, sid, 268), (212, 227))

    # The icon owns a fixed slot. Even the longest title stays to its right.
    icon_path = assets / "icons/diff" / f"{level}.png"
    if icon_path.is_file():
        with Image.open(icon_path) as source:
            icon = ImageOps.contain(source.convert("RGBA"), (50, 50), LANCZOS)
        page.alpha_composite(icon, (525 - icon.width // 2, 264 - icon.height // 2))
    else:
        _field(page, f"Lv{level}", digits, (500, 252, 50, 24), centered=True, fill="white")
    _field(page, _single_line_title(page, title, chinese), chinese, TITLE_BOX, fill="white")

    rows = details(favorite, duration_seconds(song))
    for i, value in enumerate(rows):
        font = digits if i == 0 and value.isdecimal() else chinese
        _field(page, value, font, (582, 310 + i * 44, 383, 23), fill="white")

    draw_radars(page, sid, level)
    paste_qr(page, qr_code(QR_TEXT))
    return page
