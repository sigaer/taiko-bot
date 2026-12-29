"""Annual song card and the two-line plain text QR on page three."""
from PIL import Image, ImageOps

from taiko_bot.public_catalog_cache import song_index
from taiko_bot.runtime.paths import root
from .favorite import details, duration_seconds
from .layout import LANCZOS, _field, paste_qr
from .radar import draw_radars

QR_TEXT = '"听说有人打到了110万..."\n"是真的吗？"'


def _qr():
    import cv2

    modules = Image.fromarray(cv2.QRCodeEncoder_create().encode(QR_TEXT))
    return modules.resize((modules.width * 3, modules.height * 3), Image.Resampling.NEAREST)


def song_page(assets, favorite, digits, chinese):
    sid, level = favorite.song_no, favorite.level
    song = song_index(root() / "songs/song_data.json").get(sid, {})
    title = song.get("song_name") or song.get("song_name_jp") or f"ID {sid}"
    with Image.open(assets / "taiko2026/song.png") as template:
        page = template.convert("RGBA")

    cover = assets / "cover" / f"{sid}.png"
    if cover.is_file():
        with Image.open(cover) as source:
            page.alpha_composite(ImageOps.fit(source.convert("RGBA"), (268, 268), LANCZOS), (212, 227))
    else:
        _field(page, title, chinese, (220, 300, 250, 120), centered=True, fill="white")

    title_width = _field(page, title, chinese, (500, 242, 394, 43), fill="white")
    with Image.open(assets / "icons/diff" / f"{level}.png") as source:
        icon = ImageOps.contain(source.convert("RGBA"), (55, 55), LANCZOS)
    page.alpha_composite(icon, (500 + title_width + 26, 264 - icon.height // 2))

    rows = details(favorite, duration_seconds(song))
    for i, value in enumerate(rows):
        font = digits if i == 0 and value.isdecimal() else chinese
        _field(page, value, font, (582, 310 + i * 44, 383, 23), fill="white")

    draw_radars(page, sid, level)
    paste_qr(page, _qr())
    return page
