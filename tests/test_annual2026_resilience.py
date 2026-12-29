"""Ticket-specific failures and text bounds, using synthetic data only."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageFont
import pytest

from taiko_bot.runtime.player.center.annual2026 import (
    artwork, fields, layout, performance, player, radar, song,
)


def test_sparse_profile_and_incremental_sections():
    raw = {"profile": {"mydon_name": "  小咚  ", "gameCostume": {"mydon_name": " ", "title": None}},
           "dojo": "old", "achievement": None, "songs": [None]}
    current = player.clean_record(raw)
    info = fields.ticket(current, 1, datetime.now())
    assert (info.name, info.gate, info.seat) == ("小咚", "待定", "待定")
    assert player.profile_fields(raw)["gameCostume"]["title"] == ""
    assert raw["songs"] == [None] and raw["dojo"] == "old"
    assert player.clean_record({"songs": []}) == {"songs": []}
    assert player.profile_fields({"songs": [{}]})["gameCostume"]["mydon_name"] == "太鼓玩家"
    assert player.clean_record({"dojo": {"scores": 4}, "profile": {"gameCostume": "bad"}}) == {
        "dojo": {}, "profile": {"gameCostume": {}}}


@pytest.mark.parametrize("contents", [None, "bad json", "{}", '{"ratings":[5]}'])
def test_no_fabricated_seat_if_distribution_unavailable(tmp_path, monkeypatch, contents):
    from taiko_bot.runtime.player.center.b30_support import score_calculator as calc
    monkeypatch.setattr(fields, "root", lambda: tmp_path)
    monkeypatch.setattr(calc, "compute_all_from_userdata_records", Mock(return_value=[1]))
    monkeypatch.setattr(calc, "aggregate_topN_value", Mock(return_value=10.2))
    if contents:
        (tmp_path / "annual-ratings").mkdir()
        (tmp_path / "annual-ratings/distribution.json").write_text(contents)
    assert fields.player_seat([{}]) == "待定"


def test_missing_v2_does_not_remove_v1(monkeypatch):
    for module in (performance, radar):
        monkeypatch.setattr(module, "load_v2_snapshot", Mock(side_effect=OSError))
    monkeypatch.setattr(radar, "rating_resources", lambda _: (None, {(1, 4): dict.fromkeys(radar.RAW_DIM_KEYS, 88)}))
    assert performance.performance({"songs": [{}]}) == performance.Performance()
    assert radar.attributes(1, 4) == ([88] * len(radar.RAW_DIM_KEYS), None)


def test_missing_and_unreadable_art_have_same_record(tmp_path):
    (tmp_path / "cover").mkdir()
    (tmp_path / "cover/2.png").write_bytes(b"broken")
    disc = artwork.cover_image(tmp_path, 1, 47)
    assert disc.size == (47, 47) and len(disc.getcolors(10000)) > 10
    assert artwork.cover_image(tmp_path, 2, 47).tobytes() == disc.tobytes()


def test_difficulty_stays_on_left_for_both_short_and_long_titles(tmp_path, monkeypatch):
    for sub in ("taiko2026", "icons/diff", "cover"):
        (tmp_path / sub).mkdir(parents=True)
    Image.new("RGB", (1600, 900)).save(tmp_path / "taiko2026/song.png")
    Image.new("RGB", (50, 50), "red").save(tmp_path / "icons/diff/4.png")
    Image.new("RGB", (10, 10)).save(tmp_path / "cover/1.png")
    font = ImageFont.truetype("DejaVuSans.ttf", 90)
    monkeypatch.setattr(song, "duration_seconds", lambda _: None)
    monkeypatch.setattr(song, "draw_radars", Mock())
    favorite = SimpleNamespace(song_no=1, level=4, score=None, plays=1, scored_at=None)
    draw_field = Mock(wraps=song._field)
    monkeypatch.setattr(song, "_field", draw_field)
    for title in ("A", "Short\nTitle", "Dragon Ball Heroes Evil Dragon Mission Series Theme Song", "长歌名" * 12):
        draw_field.reset_mock()
        monkeypatch.setattr(song, "song_index", lambda _: {1: {"song_name": title}})
        page = song.song_page(tmp_path, favorite, font, font).convert("RGB")
        assert page.crop((500, 239, 550, 289)).getcolors() == [(2500, (255, 0, 0))]
        assert not page.crop((550, 225, 566, 295)).getbbox()
        assert not page.crop((957, 225, 1000, 295)).getbbox()
        x, y, right, bottom = page.crop((566, 225, 957, 295)).getbbox()
        assert x <= 1 and y >= 16 and bottom <= 62
        titles = [call for call in draw_field.call_args_list if call.args[3] == song.TITLE_BOX]
        assert len(titles) == 1
        label = titles[0].args[1]
        if len(title) > 30:
            assert label.endswith("…") and title.startswith(label[:-1]) and len(label) < len(title)
        else:
            assert label == " ".join(title.split())


def test_long_nickname_fits_two_lines():
    font = ImageFont.truetype("DejaVuSans.ttf", 90)
    page = Image.new("RGBA", (1600, 900))
    layout.fitted_label(page, "Nickname" * 4, font, (320, 224, 275, 58), line_height=44)
    x, y, right, bottom = page.getbbox()
    assert x >= 320 and right <= 595 and 224 <= y < 253 < bottom <= 282
