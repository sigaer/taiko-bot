from __future__ import annotations
from .paths import ROOT as _ROOT


import io

from sakura_taiko_core.recommendation.catalog_inputs import song_star_map
from taiko_bot.public_catalog_cache import load_public_json

from pathlib import Path

from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw

from .draw_dress import draw_player_info

BASE = _ROOT

PATH_SONG_DATA = BASE / "songs" / "song_data.json"

PROGRESS_BG_PATH = BASE / "assets" / "templates" / "progress_bg.png"

DEFAULT_PROGRESS_FONT_PATH = str(BASE / "assets" / "fonts" / "DDFont.ttf")

from taiko_application.score import ScorePresentationContext, RecommendationRenderer

def _load_song_star_map() -> Dict[Tuple[int, int], str]:
    stars = song_star_map(load_public_json(PATH_SONG_DATA))
    if not stars:
        raise ValueError("Missing recommendation chart stars")
    return stars


def _render_progress_profile_panel(
    userdata: Dict[str, Any],
    target_width: int,
    font_path: str | None,
) -> Image.Image:
    if not userdata:
        return Image.new("RGBA", (0, 0), (0, 0, 0, 0))
    canvas = Image.new("RGBA", (499, 1600), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(font_path, 16)
    title_font = _load_font(font_path, 16)
    box = draw_player_info(
        base=canvas,
        draw=draw,
        userdata=userdata,
        sx=1.0,
        sy=1.0,
        font=font,
        stroke_width=2,
        fill=(255, 255, 255),
        stroke_fill=(0, 0, 0),
        offset_xy=(0, 0),
        title_font=title_font,
    )
    panel = _crop_box_with_pad(canvas, box, pad=4)
    if panel.width <= 0:
        return panel
    scale = target_width / panel.width
    target_h = max(1, int(round(panel.height * scale)))
    return panel.resize((target_width, target_h), Image.LANCZOS)


def render_recommend_image_bytes(
    recs: List[Dict[str, Any]],
    *,
    title: str = "Taiko 推荐歌曲",
    subtitle: str | None = None,
    user_id: int | None = None,
    userdata: Dict[str, Any] | None = None,
    assets_base: str | Path = BASE / "assets",
    font_path: str | None = DEFAULT_PROGRESS_FONT_PATH,
    overall: bool = False,
) -> io.BytesIO:
    font_path = font_path or DEFAULT_PROGRESS_FONT_PATH
    userdata = userdata or {}
    profile_panel = _render_progress_profile_panel(userdata, 640, font_path)
    try:
        context = ScorePresentationContext(
            assets_base=Path(assets_base),
            background_path=PROGRESS_BG_PATH,
            font_path=font_path,
            profile_panel=profile_panel,
            recommendations=recs,
            song_star_map=_load_song_star_map(),
            title=title,
            subtitle=subtitle,
        )
        renderer = RecommendationRenderer
        if overall:
            from taiko_bot.overall_rating_render import OverallRatingRenderer
            renderer = OverallRatingRenderer
            if recs and 'tightest_margin' in recs[0]:
                from taiko_bot.recommendation_pilot.ease_v2_render import EaseRatingRenderer
                renderer = EaseRatingRenderer
        return renderer(context).render()
    finally:
        profile_panel.close()

def _load_font(font_path, size):
    return RecommendationRenderer(ScorePresentationContext(BASE / "assets"))._load_font(
        font_path, size
    )

def _crop_box_with_pad(image, box, pad=4):
    return RecommendationRenderer(
        ScorePresentationContext(BASE / "assets")
    )._crop_box_with_pad(image, box, pad)
