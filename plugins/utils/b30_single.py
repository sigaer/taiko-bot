"""Distributed adapter to the shared B30 card renderer (no rendering copy)."""
from taiko_application.rendering import b30_single as _shared
from taiko_bot.settings import get_settings
from .score_calculator import PAIR_ID_GROUPS
from .song_visibility import is_song_id_publicly_visible


def _profile():
    return _shared.RenderProfile(tuple(PAIR_ID_GROUPS), is_song_id_publicly_visible, False)


def _defaults(kwargs):
    root = get_settings().root_dir
    kwargs.setdefault("assets_base", root / "assets")
    kwargs.setdefault("template_path", root / "assets/templates/b30_single.png")
    kwargs.setdefault("rating_json_path", root / "songs/rating_structured_with_ids.json")
    kwargs["profile"] = _profile()
    return kwargs


def _compute_rating_for_entry(entry, rating_index, const_table):
    return _shared._compute_rating_for_entry(entry, rating_index, const_table, profile=_profile())


def render_b30_single_card(entry, song_info, **kwargs):
    # Old distributed interface does not support center-only rating overrides.
    for key in ("rating_delta", "rating_value_override"):
        if key in kwargs:
            raise TypeError(f"unexpected argument: {key}")
    return _shared.render_b30_single_card(entry, song_info, **_defaults(kwargs))


def render_b30_single_cards_from_user_data(user_data_path, **kwargs):
    kwargs.setdefault("song_db_path", get_settings().root_dir / "songs/song_data.json")
    return _shared.render_b30_single_cards_from_user_data(user_data_path, **_defaults(kwargs))


_load_rating_resources = _shared._load_rating_resources
build_song_index = _shared.build_song_index
