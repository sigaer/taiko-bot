"""Shared PSD typography and stub coordinates."""
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..display_support.font_fallback import draw_text, text_bbox, text_length


INK = "#4d4e51"
LANCZOS = Image.Resampling.LANCZOS
QR_BASE = "https://viewer.sakura-bot.cn/qqbot-cache/taiko/26/"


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


@lru_cache(maxsize=4)
def label_font(size=80):
    return ImageFont.truetype("/usr/share/fonts/NotoSansCJKSC-Black.ttf", size)


def fitted_label(page, text, font, box, *, line_height, centered=False, fill=INK):
    """Give long names two balanced lines before scaling down to the slot."""
    x, y, width, height = box
    draw = ImageDraw.Draw(page)
    label = " ".join(text.split())[:128]
    length = text_length(draw, label, font)
    if length * min(line_height, 21) <= width * font.size or len(label) < 2:
        _field(page, label, font, (x, y + (height-line_height)//2, width, line_height),
               centered=centered, fill=fill)
        return
    # Prefer word boundaries near the middle, including on mixed CJK/Latin titles.
    split = len(label) // 2
    gap = length
    for i in range(1, len(label)):
        imbalance = abs(text_length(draw, label[:i], font) * 2 - length)
        if label[i-1:i+1].isascii() and label[i-1:i+1].isalnum():
            imbalance += length * .24
        if imbalance < gap:
            split, gap = i, imbalance
    step = height // 2
    for i, part in enumerate((label[:split], label[split:])):
        _field(page, part.strip(), font, (x, y + i * step, width, step - 2),
               centered=centered, fill=fill)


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


@lru_cache(maxsize=8)
def _template(path, revision):
    with Image.open(path) as source:
        return source.convert("RGBA")


def background(assets, name):
    """Cache only the blank PSD layers. Every ticket gets a writable copy."""
    path = assets / "taiko2026" / (name + ".png")
    stat = path.stat()
    return _template(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size)).copy()


def linked_page(assets, number, target):
    page = background(assets, f"page-{number}")
    paste_qr(page, qr_code(QR_BASE + target))
    return page
