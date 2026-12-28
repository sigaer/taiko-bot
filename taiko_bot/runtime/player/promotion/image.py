"""Compose the post-costume-change frame with local assets only."""
from io import BytesIO

from PIL import Image

from taiko_bot.dan_grades import DAN_GRADE_NAMES
from ..dress_renderer import render_dress
from .plate import draw_plate, png, stamp

# Texture IDs are 1-based. The atlas captions for 名 and 超 are transposed.
GLYPHS = "一二三四五六七八九十初级段玄名超达人合格"


def layers(grade, mark):
    """StartShoudanBG selects by combo. SetShodanText selects by qualification."""
    if grade not in DAN_GRADE_NAMES or mark not in range(1, 7):
        raise ValueError("Invalid promotion")
    background = "WGR"[(mark - 1) % 3]
    ink = "w" if mark <= 3 else "g"
    glyphs = [f"{ink}_{GLYPHS.index(c)+1:02}.png" for c in DAN_GRADE_NAMES[grade] + "合格"]
    return background, glyphs


def _overlay(stage, layer, opacity, origin=(0, 0)):
    layer.putalpha(layer.getchannel("A").point(lambda a: round(a * opacity)))
    stage.alpha_composite(layer, origin)


def _draw_don(stage, assets, costume, grade):
    # ChangeDojoCostume keeps the player's palette and replaces every outfit slot.
    suit = {"costume_1": 36, "got_dan_max": grade}
    for field, default in (("color_face", 0), ("color_body", 1), ("color_limb", 3)):
        raw = str(costume.get(field))
        color = int(raw) if raw.isascii() and raw.isdecimal() and len(raw) <= 3 else default
        suit[field] = color if color < 63 else default
    don = render_dress({"profile": {"gameCostume": suit}}, assets / "dress")
    don = don.crop(don.getbbox())
    scale = min(324 / don.width, 246 / don.height)
    size = (round(don.width * scale), round(don.height * scale))
    stage.alpha_composite(don.resize(size, Image.Resampling.LANCZOS), (960 - size[0] // 2, 925 - size[1]))


def render_frame(profile, grade, mark, assets):
    parts = assets / "dani_shoudan"
    font = assets / "fonts" / "FZPW_GBK.ttf"
    background, glyphs = layers(grade, mark)
    stage = Image.new("RGBA", (1920, 1080), "white")
    stage.alpha_composite(png(parts / f"bg_{background}.png"))
    white = background == "W"
    _overlay(stage, png(parts / ("ray_W1.png" if white else "ray_G1.png")), .1875 if white else .25)
    for index, glyph in enumerate(glyphs):
        stage.alpha_composite(png(parts / glyph), (294 + 332 * index, 242))
    _overlay(stage, png(parts / "belt.png").resize((1136, 62)), .24, (392, 589))
    stamp(stage, font, f"段位提升至“{DAN_GRADE_NAMES[grade]}”", (960, 620), 42, 1100, 4)
    _draw_don(stage, assets, profile.get("gameCostume") or {}, grade)
    draw_plate(stage, assets, parts, font, profile, grade, mark)
    return stage


def render(profile, grade, mark, assets):
    stage = render_frame(profile, grade, mark, assets)
    output = BytesIO()
    stage.convert("RGB").save(output, format="PNG", compress_level=3)
    return output.getvalue()
