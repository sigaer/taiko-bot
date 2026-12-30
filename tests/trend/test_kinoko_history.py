"""Late Kinoko observations may change the plotted day without editing its archive."""
from datetime import datetime
import json
from types import SimpleNamespace

import pytest

from sakura_taiko_core.models.calculation import V2SongData
from taiko_bot.runtime.player.center import b30_daily, taikob_v2_data, trend_history
from taiko_store import PublicationStore


def observation(great, **meta):
    song = dict(song_no=1, level=4, high_score=great * 1000, good_cnt=great,
                ok_cnt=1000 - great, ng_cnt=0)
    return json.dumps({"_meta": meta, "songs": [song]}).encode()


@pytest.fixture
def source(tmp_path, monkeypatch):
    chart = V2SongData(1, 4, "Synthetic", 1000, 8, 9, 10, 9, 9, 9, 9, 9)
    dataset = taikob_v2_data.V2DataSnapshot({(1, 4): chart}, "synthetic", 0)
    monkeypatch.setattr(taikob_v2_data, "load_v2_snapshot", lambda: dataset)
    monkeypatch.setattr(trend_history.v2, "identity_inputs", lambda: ({}, []))
    store = PublicationStore(tmp_path, "123")
    morning = observation(800, full=True)
    with store.exclusive():
        store.commit({"current": morning, "history/data_20250101_090000_000000.json": morning})
    return store


def trend(store):
    provider = SimpleNamespace(verify_initial=lambda: None)
    with store.shared():
        trend_history.capture(provider, store.reader(), store, (False, "v2", {"N": 20, "max_days": 30}, ""))
    status, points = provider.trend_points
    assert status == "ok"
    return points


@pytest.mark.parametrize("meta", [
    dict(full=False, source="wahlap", imported_via="kinoko-history"),
    dict(full=True, source="kinoko-history-current"),
    dict(full=True, source="kinoko-import"),
])
def test_later_import_matches_fresh_replay_and_preserves_frozen_archive(source, tmp_path, meta):
    first, = trend(source)
    path = b30_daily.archive_path("123", "v2-top20", userdata_dir=tmp_path)
    frozen = path.read_bytes()
    update = {"history/data_20250101_200000_000001_kinoko-history_fixture.json":
              observation(980, **meta)}
    with source.exclusive():
        source.commit(update)
    pristine = PublicationStore(tmp_path, "456")
    morning = observation(800, full=True)
    with pristine.exclusive():
        pristine.commit({"current": morning, "history/data_20250101_090000_000000.json": morning, **update})
    expected = trend(pristine)
    assert len(expected) == 1 and expected[0][0] == datetime(2025, 1, 1, 20, 0, 0, 1)
    assert expected[0][2] > first[2] and expected[0][1] != first[1]
    assert trend(source) == expected
    assert trend(source) == expected
    assert path.read_bytes() == frozen


def test_ordinary_newer_snapshot_does_not_inherit_import_marker(source):
    before = trend(source)
    with source.exclusive():
        source.commit({
            "history/data_20250101_120000_000001.json": observation(900, full=False, imported_via="kinoko-history"),
            "history/data_20250101_200000_000000.json": observation(950, full=False, source="wahlap"),
        })
    assert trend(source) == before


def test_import_preserves_distinct_days_and_reuses_equal_timestamp(source, monkeypatch):
    with source.exclusive():
        source.commit({
            "history/data_20250101_180000_000001.json": observation(900, full=False, imported_via="kinoko-history"),
            "history/data_20250102_180000_000001.json": observation(980, full=False, imported_via="kinoko-history"),
        })
    points = trend(source)
    assert [when.day for when, _, _ in points] == [1, 2]
    assert points[0][2] < points[1][2]
    monkeypatch.setattr(trend_history.v2, "compute_all_v2_from_userdata_records",
                        lambda *a, **kw: pytest.fail("Recomputed an already measured import"))
    assert trend(source) == points


def test_unrated_import_does_not_replace_archived_rating(source):
    before = trend(source)
    with source.exclusive():
        source.commit({"history/data_20250101_180000_000001.json":
                       observation(100, full=False, imported_via="kinoko-history")})
    assert trend(source) == before
