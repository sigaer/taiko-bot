"""Assemble taiko2026 tickets on the original 1600 × 900 PSD canvases."""
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from taiko_bot.runtime.paths import root
from taiko_bot.runtime.request_timing import count, phase
from ..display_support import draw_dress as don
from ..display_support.font_fallback import text_length
from .fields import Ticket
from .layout import LANCZOS, _field, _fonts, fitted_label, label_font
from .player import profile_fields


def _draw_fields(page, info, digits, chinese):
    fitted_label(page, info.name, chinese, (320, 224, 275, 58), line_height=44)
    _field(page, info.number, digits, (774, 237, 152, 31), stretch=True)
    _field(page, info.date, digits, (771, 382, 243, 30), stretch=True)
    _field(page, info.time, digits, (347, 542, 135, 30), stretch=True)
    _field(page, info.gate, chinese, (626, 536, 118, 42), centered=True)
    if info.seat == "待定":
        _field(page, info.seat, chinese, (902, 536, 104, 42), centered=True)
    else:
        width = min(104, 35 * len(info.seat))
        _field(page, info.seat, digits, (954 - width // 2, 542, width, 31), stretch=True)


def _plate_font(draw, text, width):
    font = ImageFont.truetype(str(don.FONT_PATH), 19)
    length = text_length(draw, text, font)
    if length > width:
        return font.font_variant(size=max(1, int(19 * width / length)))
    return font


def _draw_stub(page, data, name):
    profile = profile_fields(data)
    costume = dict(profile.get("gameCostume") or {}, mydon_name=name)
    plate = str(costume.get("titleplate_id"))
    if not (plate.isascii() and plate.isdecimal() and len(plate) <= 5
            and (don.NAME_PLATE_DIR / f"name_plate_{plate}.png").is_file()):
        costume["titleplate_id"] = 0
    ach = dict(data["achievement"]) if isinstance(data.get("achievement"), dict) else {}
    for field, length in (("ary_score_rank_count", 7), ("ary_crown_count", 3)):
        values = ach.get(field)
        values = list(values[:length]) if isinstance(values, (list, tuple)) else []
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
    return dress


def _activity_pages(assets, data, info, activity, dress, digits, chinese):
    if activity.favorite:
        with phase("page.3"):
            from .song import song_page

            yield song_page(assets, activity.favorite, digits, chinese)
    if activity.months:
        with phase("page.5"):
            from .monthly import monthly_page

            yield monthly_page(assets, activity.months, chinese)
    if activity.calendar:
        with phase("page.6"):
            from .calendar import calendar_page

            yield calendar_page(assets, activity.calendar, digits, chinese)
    if not (activity.ability.trend or activity.ability.dimensions or activity.finale):
        return
    labels = label_font()
    if activity.ability.trend:
        with phase("page.7"):
            from .charts import trend_page

            yield trend_page(assets, activity.ability.trend, labels)
    if activity.ability.dimensions:
        with phase("page.8"):
            from .charts import ability_page

            yield ability_page(assets, activity.ability.dimensions, labels, chinese)
    if activity.finale:
        with phase("page.9"):
            from .poster import poster_page

            yield poster_page(assets, data, info, activity, dress, labels, chinese)


def render(data, info: Ticket, activity=None) -> bytes:
    assets = root() / "assets"
    with phase("page.1"):
        digits, chinese = _fonts(assets)
        with Image.open(assets / "taiko2026/boarding.png") as template:
            page = template.convert("RGBA")
        _draw_fields(page, info, digits, chinese)
        dress = _draw_stub(page, data, info.name)
    pages = [page]
    if info.qualification:
        with phase("page.2"):
            from .dojo import dojo_page

            grade, mark = info.qualification
            pages.append(dojo_page(assets, data.get("profile") or {}, grade, mark))
    if activity:
        pages.extend(_activity_pages(assets, data, info, activity, dress, digits, chinese))
    count("pages", len(pages))
    with phase("pages.join"):
        for stub in pages[1:]:
            _field(stub, info.time, digits, (1274, 611, 86, 20), stretch=True)
            _field(stub, info.gate, chinese, (1274, 670, 86, 26), centered=True)

        report = Image.new("RGB", (page.width, sum(item.height for item in pages)))
        y = 0
        for item in pages:
            report.paste(item, (0, y))
            y += item.height
    buf = BytesIO()
    with phase("png.encode"):
        report.save(buf, "PNG", compress_level=1)
    return buf.getvalue()
