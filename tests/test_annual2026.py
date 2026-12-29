"""Synthetic data only. Never allocate production serial numbers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageFont
import pytest

from taiko_bot.runtime.player.center import annual2026
from taiko_bot.runtime.player.center.annual2026 import fields, image, store
from taiko_bot.runtime.player.authority import TinfoDenied


def player(grade):
    return {"profile": {"gameCostume": {"mydon_name": "小咚", "got_dan_max": grade}}}


@pytest.mark.parametrize("grade,gate", enumerate(fields.GATES, 6))
def test_ticket(grade, gate):
    assert fields.ticket(player(str(grade)), 21, datetime(2026, 1, 2, 3, 4)) == fields.Ticket(
        "小咚", "00021", "20260102", "03.04", gate, "待定"
    )


def test_badge_and_passed_dojo_fallbacks():
    for grade in (None, 0, 5, 20, -1, "bad"):
        assert fields.gate_for(player(grade)) == "待定"
    data = player(0)
    data["profile"]["gameCostume"].update(dan_name={"grade": "06"}, is_disp_dan_on=False)
    assert fields.gate_for(data) == "一"
    data["dojo"] = {"levelList": [0] * 15 + [4, 0]}
    assert fields.gate_for(data) == "十一"
    with pytest.raises(fields.MissingProfile):
        fields.ticket({}, 1, datetime.now())


def test_ticket_uses_the_mark_for_the_gate_only():
    data = player(16)
    costume = data["profile"]["gameCostume"]
    costume.update(dan_name={"grade": 15, "level": 6}, is_disp_dan_on=False)
    data["dojo"] = {"levelList": [0] * 14 + [6]}
    assert fields.ticket(data, 1, datetime.now()).qualification is None
    costume["dan_name"] = {"grade": "16", "level": "04"}
    assert fields.ticket(data, 1, datetime.now()).qualification == (16, 4)
    data["dojo"]["scores"] = [{"dan_id": "16", "highscore_dan_result": "02"}]
    assert fields.ticket(data, 1, datetime.now()).qualification == (16, 2)
    data["dojo"]["levelList"].append(0)
    assert fields.ticket(data, 1, datetime.now()).qualification is None
    data["dojo"]["levelList"].extend([1, 3])
    info = fields.ticket(data, 1, datetime.now())
    assert (info.gate, info.qualification) == ("十三", (18, 3))


@pytest.mark.parametrize("mark,icon", [(1, 2), (2, 4), (3, 6), (4, 3), (5, 5), (6, 7)])
def test_dojo_frame_and_stamp_share_the_same_mark(monkeypatch, tmp_path, mark, icon):
    from taiko_bot.runtime.player.center.annual2026 import dojo

    layers = tmp_path / "taiko2026"
    layers.mkdir()
    icons = tmp_path / "icons/dani"
    icons.mkdir(parents=True)
    Image.new("RGB", (1600, 900), "white").save(layers / "dojo.png")
    Image.new("RGBA", (799, 590), "white").save(layers / "photo-mask.png")
    Image.new("L", (123, 123), 0).save(layers / "dojo-qr.png")
    Image.new("RGBA", (250, 220), "red").save(icons / f"{icon}.png")
    frame = Mock(return_value=Image.new("RGBA", (320, 180), "blue"))
    monkeypatch.setattr(dojo, "render_frame", frame)
    profile = player(19)["profile"]
    page = dojo.dojo_page(tmp_path, profile, 19, mark)
    frame.assert_called_once_with(profile, 19, mark, tmp_path)
    assert page.getpixel((580, 500))[:3] == (0, 0, 255)
    assert page.getpixel((1306, 454))[:3] == (255, 0, 0)
    assert page.getpixel((1437, 660))[:3] == (0, 0, 0)


def test_dojo_page_is_optional_and_reuses_ticket_fields(monkeypatch, tmp_path):
    from taiko_bot.runtime.player.center.annual2026 import dojo

    layers = tmp_path / "assets/taiko2026"
    layers.mkdir(parents=True)
    Image.new("RGB", (1600, 900), "blue").save(layers / "boarding.png")
    monkeypatch.setattr(image, "root", lambda: tmp_path)
    monkeypatch.setattr(image, "_fonts", lambda _: ("digits", "chinese"))
    monkeypatch.setattr(image, "_draw_stub", Mock())
    field = Mock()
    monkeypatch.setattr(image, "_field", field)
    monkeypatch.setattr(image, "fitted_label", field)
    second = Mock(return_value=Image.new("RGBA", (1600, 900), "red"))
    monkeypatch.setattr(dojo, "dojo_page", second)
    data = player(0)
    when = datetime(2026, 12, 1, 8, 32)
    first = image.render(data, fields.ticket(data, 1, when))
    assert Image.open(BytesIO(first)).size == (1600, 900)
    second.assert_not_called()
    data["dojo"] = {"levelList": [0] * 15 + [5]}
    report = Image.open(BytesIO(image.render(data, fields.ticket(data, 1, when))))
    assert report.size == (1600, 1800)
    assert report.getpixel((0, 899)) == (0, 0, 255)
    assert report.getpixel((0, 900)) == (255, 0, 0)
    second.assert_called_once_with(tmp_path / "assets", data["profile"], 16, 5)
    assert [c.args[1] for c in field.call_args_list if c.args[0] is second.return_value] == ["08.32", "十一"]


def test_all_seat_boundaries():
    assert fields.seat_for(64.01) == "64A"
    assert fields.seat_for(64.06) == "64B"
    for i in range(100):
        assert fields.seat_for(f"64.{i:02}") == "64" + "ABCDEFGHIJKLMNOPQRST"[i // 5]
    assert fields.seat_for(0) == "0A"
    assert fields.seat_for(99.99) == "99T"


def test_viewer_top_percent_ties_and_rounding():
    ratings = [12] * 4 + [10] * 2 + [5] * 14
    assert fields.annual_top_percent(10.00001, ratings) == Decimal("27.50")
    assert fields.annual_top_percent(9.5, ratings) == 35
    assert fields.annual_top_percent(1, ratings) == 100
    assert fields.annual_top_percent(15, [1] * 32) == Decimal("3.13")
    with pytest.raises(ValueError):
        fields.annual_top_percent(10, ratings[1:])


def test_higher_rating_moves_toward_front_rows():
    ratings = list(range(1, 101))
    seats = [fields.seat_for(fields.annual_top_percent(rt, ratings)) for rt in (100, 90, 37, 1)]
    assert seats == ["1A", "11A", "64A", "100A"]


def test_seat_uses_b20_and_anonymous_distribution(monkeypatch, tmp_path):
    from taiko_bot.runtime.player.center.b30_support import score_calculator as calc
    monkeypatch.setattr(fields, "root", lambda: tmp_path)
    (tmp_path / "annual-ratings").mkdir()
    (tmp_path / "annual-ratings/distribution.json").write_text('{"ratings":' + str([7] * 10000) + '}')
    compute, aggregate = Mock(return_value=[1]), Mock(return_value=7.5)
    monkeypatch.setattr(calc, "compute_all_from_userdata_records", compute)
    monkeypatch.setattr(calc, "aggregate_topN_value", aggregate)
    assert fields.player_seat([{"level": 4}]) == "0A"
    aggregate.assert_called_once_with([1], "AI_rating", 20)


def test_gate_center_and_nickname_fit():
    font = ImageFont.truetype("DejaVuSans.ttf", 90)
    for value in ("1", "14", "Pending"):
        canvas = Image.new("RGBA", (1600, 900))
        image._field(canvas, value, font, (626, 536, 118, 42), centered=True)
        x0, _, x1, _ = canvas.getbbox()
        assert abs((x0 + x1) / 2 - 685) <= 1
    canvas = Image.new("RGBA", (1600, 900))
    image._field(canvas, "Nickname" * 3, font, (320, 231, 275, 44))
    assert canvas.getbbox()[2] <= 595


def test_ticket_panel_uses_even_rows_for_icons_and_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(image.don, "FONT_PATH", "DejaVuSans.ttf")
    monkeypatch.setattr(image.don, "draw_player_info", lambda **kwargs: None)
    monkeypatch.setattr(image.don, "build_dress_image", lambda _: Image.new("RGBA", (1, 1), "white"))
    monkeypatch.setattr(image.don, "TEMPLATES_DIR", tmp_path)
    monkeypatch.setattr(image.don, "ICONS_DIR", tmp_path)
    for group, names in (("rank", range(2, 9)), ("crown", ("clear", "full", "dondaful"))):
        (tmp_path / group).mkdir()
        for name in names:
            Image.new("RGBA", (32, 32), "blue").save(tmp_path / group / f"{name}.png")
    page = Image.new("RGBA", (1600, 900))
    data = player(16)
    data["achievement"] = {
        "ary_score_rank_count": [6, 78, 268, 672, 167, 5, 0],
        "ary_crown_count": [917, 186, 0],
    }
    image._draw_stub(page, data, "Don")

    panel = page.crop((1133, 585, 1485, 789))
    for row, y in enumerate((35, 79, 123, 167)):
        for col, (icon, count) in enumerate(((31, 80), (144, 193), (256, 306))):
            for x, radius in ((count, 28), (icon, 19)):
                cell = panel.crop((x - radius, y - 22, x + radius, y + 22))
                if row == 0 and col < 2:  # Reserved for the difficulty badge.
                    assert cell.getbbox() is None
                    continue
                _, top, _, bottom = cell.getbbox()
                assert abs((top + bottom) / 2 - cell.height / 2) <= 1


@pytest.fixture
def folder(monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    return tmp_path / "storage/taiko2026"


def target(user):
    return SimpleNamespace(user_id=user, members=(user,))


def test_issue_once_concurrently_and_reuse_after_restart(folder):
    generated = Mock(side_effect=lambda num: str(num).encode())
    with ThreadPoolExecutor(8) as pool:
        tickets = list(pool.map(lambda user: store.get_or_issue(target(user), generated), list("abacbadb")))
    assert len(set(tickets)) == 4
    assert tickets[0] == tickets[2] == tickets[5]
    assert generated.call_count == 4
    assert sorted(path.name[:5] for path in folder.iterdir()) == ["00001", "00002", "00003", "00004"]
    assert store.get_or_issue(target("a"), None) == tickets[0]


def test_publication_and_authorization_failure_dont_consume_numbers(folder, monkeypatch):
    provider = Mock()
    provider.verify.side_effect = TinfoDenied
    private = SimpleNamespace(current=player(19), current_failure=None)
    monkeypatch.setattr(image, "render", lambda *_: b"png")
    with pytest.raises(TinfoDenied):
        store.get_or_issue(target("x"), lambda n: annual2026.generate(provider, private, n))
    with monkeypatch.context() as m:
        m.setattr(store.os, "replace", Mock(side_effect=OSError))
        with pytest.raises(OSError):
            store.get_or_issue(target("x"), lambda n: b"png")
    assert list(folder.iterdir()) == []
    merged = SimpleNamespace(user_id="u0", members=("a", "b"))
    assert store.get_or_issue(merged, str_bytes) == b"1"
    merged.members = ("a", "c")
    assert store.get_or_issue(merged, str_bytes) == b"2"


def str_bytes(value):
    return str(value).encode()


def test_already_issued_ticket_does_not_wait_for_another_render(folder):
    started, release = Event(), Event()

    def slow_render(number):
        started.set()
        assert release.wait(8)
        return str_bytes(number)

    assert store.get_or_issue(target("existing"), str_bytes) == b"1"
    with ThreadPoolExecutor(2) as pool:
        pending = pool.submit(store.get_or_issue, target("new"), slow_render)
        try:
            assert started.wait(3)
            repeat = pool.submit(store.get_or_issue, target("existing"), None)
            assert repeat.result(timeout=3) == b"1"
        finally:
            release.set()
        assert pending.result(timeout=3) == b"2"


def test_annual_worker_trace_distinguishes_cached_issue_without_identity(folder, monkeypatch):
    import asyncio
    import json
    from time import perf_counter_ns
    from taiko_bot.runtime.request_timing import RequestTrace

    private = SimpleNamespace(authorized_target=target("secret-account"))
    render = Mock(return_value=b"png")
    monkeypatch.setattr(annual2026, "generate", render)
    rows = []

    async def request():
        with RequestTrace(platform="qq_official", profile="center", emit=rows.append).scope():
            return await asyncio.to_thread(annual2026._prepare_image, None, private, True, perf_counter_ns())

    assert asyncio.run(request()) == asyncio.run(request()) == b"png"
    render.assert_called_once()
    first, repeat = rows
    assert first["counts"] == {"cache.miss": 1}
    assert repeat["counts"] == {"cache.hit": 1}
    assert "secret-account" not in json.dumps(rows)
    for row, stage in [(first, "ticket.save"), (repeat, "ticket.read")]:
        assert {stage, "worker.wait", "delivery.encode", "ticket.lookup"} <= {s["name"] for s in row["spans"]}
