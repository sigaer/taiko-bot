"""Assemble taiko2026 tickets on the original 1600 × 900 PSD canvases."""
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from taiko_bot.runtime.paths import root
from ..display_support import draw_dress as don
from ..display_support.font_fallback import draw_text, text_bbox, text_length
from .fields import Ticket

INK = "#4d4e51"
LANCZOS = Image.Resampling.LANCZOS


def _field(page, text, font, box, *, centered=False, stretch=False):
    """Place the ink itself so one- and two-character gates have the same center."""
    x, y, width, height = box
    left, top, right, bottom = text_bbox(ImageDraw.Draw(page), text, font)
    tile = Image.new("RGBA", (round(right - left) + 8, round(bottom - top) + 8))
    draw_text(ImageDraw.Draw(tile), (4 - left, 4 - top), text, font, INK, stroke_width=int(stretch))
    bounds = tile.getbbox()
    if not bounds:
        return
    tile = tile.crop(bounds)
    w, h = width, height
    if not stretch:
        scale = min(0.5, width / tile.width, height / tile.height)
        w, h = max(1, round(tile.width * scale)), max(1, round(tile.height * scale))
    page.alpha_composite(tile.resize((w, h), LANCZOS),
                         (x + ((width - w) // 2 if centered else 0), y + (height - h) // 2))


def _fonts(assets):
    original = assets / "taiko2026/FZCQK.TTF"
    if original.is_file():
        digits = chinese = ImageFont.truetype(str(original), 90)
    else:
        digits = ImageFont.truetype(str(assets / "fonts/FOT-RodinNTLG_Pro_DB.otf"), 90)
        chinese = ImageFont.truetype("/usr/share/fonts/NotoSerifCJKSC-Black.ttf", 90)
    return digits, chinese


def _draw_fields(page, info, digits, chinese):
    _field(page, info.name, chinese, (320, 231, 275, 44))
    _field(page, info.number, digits, (774, 237, 152, 31), stretch=True)
    _field(page, info.date, digits, (771, 382, 243, 30), stretch=True)
    _field(page, info.time, digits, (347, 544, 135, 30), stretch=True)
    _field(page, info.gate, chinese, (626, 536, 118, 42), centered=True)
    if info.seat == "待定":
        _field(page, info.seat, chinese, (902, 536, 104, 42), centered=True)
    else:
        width = min(104, 35 * len(info.seat))
        _field(page, info.seat, digits, (954 - width // 2, 541, width, 31), stretch=True)


def _plate_font(draw, text, width):
    font = ImageFont.truetype(str(don.FONT_PATH), 19)
    length = text_length(draw, text, font)
    if length > width:
        return font.font_variant(size=max(1, int(19 * width / length)))
    return font


def _draw_stub(page, data, name):
    profile = data["profile"]
    costume = dict(profile.get("gameCostume") or {}, mydon_name=name)
    plate = str(costume.get("titleplate_id"))
    if not (plate.isascii() and plate.isdecimal() and len(plate) <= 5
            and (don.NAME_PLATE_DIR / f"name_plate_{plate}.png").is_file()):
        costume["titleplate_id"] = 0
    ach = dict(data.get("achievement") or {})
    for field, length in (("ary_score_rank_count", 7), ("ary_crown_count", 3)):
        values = list(ach.get(field) or [])
        ach[field] = values + [0] * max(0, length - len(values))
    player = dict(data, profile=dict(profile, gameCostume=costume), achievement=ach)
    draw = ImageDraw.Draw(page)
    style = dict(base=page, draw=draw, userdata=player, fill="white", stroke_fill="black", stroke_width=2)
    scale = 406 / don.PLAYER_PLATE_SIZE[0]
    x, y = don.PLAYER_PLATE_XY
    don.draw_player_info(**style, sx=scale, sy=scale,
                         font=_plate_font(draw, name, 166 if costume.get("is_disp_dan_on") else 300),
                         title_font=_plate_font(draw, costume.get("title") or name, 300),
                         offset_xy=(1106 - round(x * scale), 217 - round(y * scale)))

    dress = don.build_dress_image(player)
    dress = dress.crop(dress.getbbox())
    size = min(294 / dress.width, 235 / dress.height)
    w, h = round(dress.width * size), round(dress.height * size)
    page.alpha_composite(dress.resize((w, h), LANCZOS), (1309 - w // 2, 448 - h // 2))

    x, y, right, bottom = don.ACH_BOX
    panel_w, panel_h = don.ACH_PANEL_SIZE
    sx, sy = panel_w / (right - x), panel_h / (bottom - y)
    don.draw_achievement_overview(**style, sx=sx, sy=sy, font=ImageFont.truetype(str(don.FONT_PATH), 22),
                                  offset_xy=(1133 - round(x * sx), 585 - round(y * sy)))


def render(data, info: Ticket) -> bytes:
    assets = root() / "assets"
    digits, chinese = _fonts(assets)
    with Image.open(assets / "taiko2026/boarding.png") as template:
        page = template.convert("RGBA")
    _draw_fields(page, info, digits, chinese)
    _draw_stub(page, data, info.name)
    pages = [page]
    if info.qualification:
        from .dojo import dojo_page

        grade, mark = info.qualification
        second = dojo_page(assets, data["profile"], grade, mark)
        _field(second, info.time, digits, (1274, 608, 86, 20), stretch=True)
        _field(second, info.gate, chinese, (1274, 669, 86, 26), centered=True)
        pages.append(second)

    report = Image.new("RGB", (page.width, sum(item.height for item in pages)))
    y = 0
    for item in pages:
        report.paste(item, (0, y))
        y += item.height
    buf = BytesIO()
    report.save(buf, "PNG")
    return buf.getvalue()
