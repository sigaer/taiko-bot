"""Shared PSD typography and stub coordinates."""
from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..display_support.font_fallback import draw_text, text_bbox


INK = "#4d4e51"
LANCZOS = Image.Resampling.LANCZOS


def _field(page, text, font, box, *, centered=False, stretch=False, fill=INK):
    """Fit the ink inside its slot and return its width for adjacent icons."""
    x, y, width, height = box
    left, top, right, bottom = text_bbox(ImageDraw.Draw(page), text, font)
    tile = Image.new("RGBA", (round(right - left) + 8, round(bottom - top) + 8))
    draw_text(ImageDraw.Draw(tile), (4 - left, 4 - top), text, font, fill, stroke_width=int(stretch))
    bounds = tile.getbbox()
    if not bounds:
        return 0
    tile = tile.crop(bounds)
    w, h = width, height
    if not stretch:
        scale = min(0.5, width / tile.width, height / tile.height)
        w, h = max(1, round(tile.width * scale)), max(1, round(tile.height * scale))
    page.alpha_composite(tile.resize((w, h), LANCZOS),
                         (x + ((width - w) // 2 if centered else 0), y + (height - h) // 2))
    return w


def _fonts(assets):
    original = assets / "taiko2026/FZCQK.TTF"
    if original.is_file():
        digits = chinese = ImageFont.truetype(str(original), 90)
    else:
        digits = ImageFont.truetype(str(assets / "fonts/FOT-RodinNTLG_Pro_DB.otf"), 90)
        chinese = ImageFont.truetype("/usr/share/fonts/NotoSerifCJKSC-Black.ttf", 90)
    return digits, chinese


def qr_code(text):
    import cv2

    modules = Image.fromarray(cv2.QRCodeEncoder_create().encode(text))
    return modules.resize((modules.width * 3, modules.height * 3), Image.Resampling.NEAREST)


def paste_qr(page, code):
    origin = (1437 - code.width // 2, 660 - code.height // 2)
    page.paste("black", origin, ImageOps.invert(code.convert("L")))


def linked_page(assets, number, target):
    with Image.open(assets / f"taiko2026/page-{number}.png") as template:
        page = template.convert("RGBA")
    paste_qr(page, qr_code(f"https://viewer.sakura-bot.cn/qqbot-cache/taiko/26/{target}"))
    return page
