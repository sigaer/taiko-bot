"""Assemble taiko2026 tickets on the original 1600 × 900 PSD canvases."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zlib import Z_RLE

from PIL import Image, ImageDraw, ImageFont

from taiko_bot.runtime.paths import root
from taiko_bot.runtime.request_timing import count, phase, submit_timed
from ..display_support import draw_dress as don
from ..display_support.font_fallback import text_length
from .fields import Ticket
from .layout import LANCZOS, background, _field, _fonts, fitted_label, label_font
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


def _independent_pages(pool, assets, data, info, activity, digits, chinese):
    # Schedule in ticket order. Pages own separate canvases; the poster needs
    # the first page's costume and is scheduled after that page is ready.
    if info.qualification:
        from .dojo import dojo_page
        yield submit_timed(pool, "page.2", dojo_page, assets, data.get("profile") or {}, *info.qualification)
    if not activity:
        return
    if activity.favorite:
        from .song import song_page
        yield submit_timed(pool, "page.3", song_page, assets, activity.favorite, digits, chinese)
    if activity.months:
        from .monthly import monthly_page
        yield submit_timed(pool, "page.5", monthly_page, assets, activity.months, chinese)
    if activity.calendar:
        from .calendar import calendar_page
        yield submit_timed(pool, "page.6", calendar_page, assets, activity.calendar, digits, chinese)
    if activity.ability.trend:
        from .charts import trend_page
        yield submit_timed(pool, "page.7", trend_page, assets, activity.ability.trend, label_font())
    if activity.ability.dimensions:
        from .charts import ability_page
        yield submit_timed(pool, "page.8", ability_page, assets, activity.ability.dimensions, label_font(), chinese)


def _pages(data, info, activity):
    assets = root() / "assets"
    digits, chinese = _fonts(assets)
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = list(_independent_pages(pool, assets, data, info, activity, digits, chinese))
        with phase("page.1"):
            page = background(assets, "boarding")
            _draw_fields(page, info, digits, chinese)
            dress = _draw_stub(page, data, info.name)
        if activity and activity.finale:
            from .poster import poster_page
            pending.append(submit_timed(pool, "page.9", poster_page, assets, data, info, activity,
                                        dress, label_font(), chinese))
        pages = [page] + [task.result() for task in pending]
    for stub in pages[1:]:
        _field(stub, info.time, digits, (1274, 611, 86, 20), stretch=True)
        _field(stub, info.gate, chinese, (1274, 670, 86, 26), centered=True)
    return pages


def _assemble(data, info, activity):
    with phase("pages.render"):
        pages = _pages(data, info, activity)
    count("pages", len(pages))
    with phase("pages.join"):
        report = Image.new("RGB", (pages[0].width, sum(item.height for item in pages)))
        y = 0
        for item in pages:
            report.paste(item, (0, y))
            y += item.height
    return report


def render(data, info: Ticket, activity=None, on_report=None) -> bytes:
    report = _assemble(data, info, activity)
    if on_report is not None:
        on_report(report)
    buf = BytesIO()
    with phase("png.encode"):
        report.save(buf, "PNG", compress_level=1, compress_type=Z_RLE)
    return buf.getvalue()
