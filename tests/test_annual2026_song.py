"""Only synthetic history and artwork. No real player or shared cache access."""
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import ImageFont

from taiko_bot.runtime.player.authority import TinfoUnavailable
from taiko_bot.runtime.player.center.annual2026 import favorite, performance, radar, song
from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider, _digest


def chart(sid, level, plays, score=999999, when="2026-06-25 04:05:00"):
    return dict(song_no=sid, level=level, stage_cnt=plays, high_score=score, highscore_datetime=when)


def snapshot(when, *rows, full=True):
    return datetime.fromisoformat(when), {
        "_meta": {"source": "wahlap", "full": full, "source_account": "fixture"},
        "songs": list(rows),
    }


@pytest.fixture(autouse=True)
def synthetic_catalog(monkeypatch, tmp_path):
    monkeypatch.setattr(performance, "root", lambda: tmp_path)
    monkeypatch.setattr(performance, "song_index", lambda _: {})
    monkeypatch.setattr(favorite, "performance", lambda *args: performance.Performance())
    monkeypatch.setattr("taiko_bot.catalog_identity.load_identity_map", lambda _: {})


def select(*rows):
    return favorite.select_activity(rows, rows[-1][1], "fixture", datetime(2027, 1, 2)).favorite


def test_natural_year_adds_all_levels_but_score_and_date_come_from_favorite_level():
    result = select(
        snapshot("2025-12-31", chart(1, 4, 1), chart(1, 5, 1), chart(2, 4, 999)),
        snapshot("2026-01-01", chart(1, 5, 4), chart(2, 4, 1006), full=False),
        snapshot("2026-12-31T23:59:59", chart(1, 4, 6, 900123, "2026-09-01 12:34:56"), full=False),
        snapshot("2027-01-01", chart(2, 4, 1300), full=False),
    )
    assert result == favorite.Favorite(1, 4, 8, 900123, datetime(2026, 9, 1, 12, 34, 56))


def test_favorite_ties_use_active_days_then_song_id_then_harder_level():
    start = snapshot("2025-12-31", chart(1, 3, 2), chart(2, 4, 1), chart(2, 5, 1), chart(3, 4, 1))
    mid = snapshot("2026-06-01", chart(1, 3, 6), chart(2, 4, 3), chart(3, 4, 3), full=False)
    end = snapshot("2026-07-01", chart(2, 5, 3), chart(3, 4, 5), full=False)
    pick = select(start, mid, end)
    assert (pick.song_no, pick.level, pick.plays) == (2, 5, 4)


def test_lifetime_total_alone_is_not_a_yearly_count():
    assert select(snapshot("2026-12-31", chart(1, 4, 700))) is None
    assert select(snapshot("2025-12-31", chart(1, 4, 700))) is None


def test_history_requires_same_publication():
    provider = TinfoHostProvider(connection_factory=None, userdata_root=".")
    provider.verify = Mock()
    view = Mock(publication="new")
    store = Mock()
    store.shared.return_value = nullcontext()
    store.reader.return_value = view
    provider._store = Mock(return_value=store)
    private = SimpleNamespace(authorized_target=SimpleNamespace(user_id="fixture"),
                              provenance=SimpleNamespace(current_view=_digest("old"), dependency_hash=None))
    with pytest.raises(TinfoUnavailable):
        provider.annual_history(private)
    view.history_names.assert_not_called()


def test_exact_duration_beats_a_different_submission_and_never_uses_demo_time(monkeypatch):
    monkeypatch.setattr(favorite, "load_public_json", lambda _: [
        {"id": "other", "nijiiroId": 10, "duration": 10},
        {"id": "match", "duration": 129, "demoEnd": 12},
    ])
    seconds = favorite.duration_seconds({"ourtaiko_ids": ["match"], "nijiiro_id": 10})
    info = favorite.Favorite(10, 4, 388, 989900, datetime(2026, 3, 2))
    assert favorite.details(info, seconds) == (
        "989900", "388次，相当于看了9.7遍《牛来》", "2026年03月02日", "相当于买了1对官私",
    )
    assert favorite.details(info, None)[1] == "388次"


def test_radar_uses_chart_attributes_and_a_transparent_background(monkeypatch):
    v1 = dict(zip(radar.RAW_DIM_KEYS, range(10, 70, 10)))
    v2 = SimpleNamespace(stamina=5, handspeed=6, burst=7, rhythm=8, complex=9)
    monkeypatch.setattr(radar, "rating_resources", lambda _: (None, {(2, 4): v1}))
    monkeypatch.setattr(radar, "load_v2_snapshot", lambda: SimpleNamespace(song_map={(2, 4): v2}))
    assert radar.attributes(2, 4) == ([10, 20, 30, 40, 50, 60], [5, 6, 7, 8, 9])
    assert radar.attributes(2, 2)[1] is None
    tile = radar._radar("ABCDE", [5, 6, 7, 8, 9], 15.5, (20, 110, 100),
                        ImageFont.truetype("DejaVuSans.ttf", 51))
    assert tile.getpixel((0, 0))[3] == 0
    assert tile.getbbox() is not None


def test_qr_decodes_as_two_quoted_lines():
    import cv2
    import numpy as np

    decoded = cv2.QRCodeDetector().detectAndDecode(np.array(song.qr_code(song.QR_TEXT)))[0]
    assert decoded == '"听说有人打到了110万..."\n"是真的吗？"'


def test_monthly_plays_use_trusted_dates_and_combine_levels():
    rows = [
        snapshot("2025-12-31", chart(1, 4, 10), chart(1, 5, 5), chart(2, 4, 3)),
        snapshot("2026-02-01", dict(chart(1, 4, 13), update_datetime="2026-01-31 20:05:00"),
                 dict(chart(1, 5, 8), update_datetime="2026-01-31 21:00:00"),
                 dict(chart(2, 4, 8), update_datetime="2026-01-31 21:10:00"), full=False),
        snapshot("2026-04-23", chart(2, 4, 16), full=False),
        snapshot("2026-12-31", dict(chart(2, 4, 27), update_datetime="2026-12-30 23:00:00"), full=False),
        snapshot("2027-01-02", dict(chart(2, 4, 99), update_datetime="2027-01-01 23:00:00"), full=False),
    ]
    activity = favorite.select_activity(rows, rows[-1][1], "fixture", datetime(2027, 1, 3))
    assert (activity.favorite.song_no, activity.favorite.plays) == (2, 24)
    assert activity.calendar["days"] == [
        {"date": "2026-01-31", "playCount": 11}, {"date": "2026-12-30", "playCount": 11},
    ]
    assert activity.months == (favorite.Month(11, 1),) + (favorite.Month(),) * 10 + (favorite.Month(11, 2),)


def test_no_month_inferred_from_sync_time():
    rows = [snapshot("2025-12-31", chart(1, 4, 1)), snapshot("2026-07-01", chart(1, 4, 99))]
    activity = favorite.select_activity(rows, rows[-1][1], "fixture", datetime(2026, 12, 31))
    assert activity.favorite.plays == 98 and activity.months == () and activity.calendar is None
