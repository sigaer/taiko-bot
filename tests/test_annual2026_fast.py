"""Compare incremental annual rendering with the same full daily score calculations."""
from datetime import datetime, timedelta
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

from taiko_bot.offline.annual_summary.snapshots import rebuild_captured_history, select_window
from taiko_bot.runtime.player.center.annual2026 import layout, performance
from taiko_bot.runtime.player.center.annual2026.daily import daily_results


def test_daily_changes_match_full_rescore_with_version_swaps_and_corrections(monkeypatch):
    v2 = performance.v2
    versions = {1: 1, 2: 1}
    monkeypatch.setattr(v2, "identity_inputs", lambda: (versions, [(1, 2)]))
    chart_map = {(n, 4): v2.V2SongData(n, 4, str(n), 100, 6.0, 7.0, 8.0, 7, 6, 5, 7, 8)
                 for n in range(1, 41)}
    snapshot = SimpleNamespace(revision="test", song_map=chart_map)
    monkeypatch.setattr(performance, "load_v2_snapshot", lambda: snapshot)
    base = datetime(2026, 1, 1)
    rows = []

    def score(n, great):
        return dict(song_no=n, level=4, good_cnt=great, ok_cnt=100-great, ng_cnt=0,
                    stage_cnt=1, high_score=great*10000)

    def add(day, songs, *, full=False, removed=(), hour=12):
        rows.append((base + timedelta(days=day, hours=hour), {
            "_meta": {"full": full, "source": "wahlap", "source_account": "fixture"},
            "songs": songs, "songs_removed": [(sid, 4) for sid in removed],
        }))

    add(0, [score(n, 92) for n in range(1, 41)], full=True)
    add(1, [score(2, 97)])
    add(2, [score(1, 99)], hour=8)
    add(2, [score(4, 95)])
    add(3, [], removed=(1, 4))
    add(4, [score(2, 32)])
    add(5, [score(2, 93), score(1, 94), score(3, 92)], full=True)
    add(6, [], full=True)
    add(7, [score(40, 95)])
    add(8, [score(1, 99)])
    history = rebuild_captured_history(rows, rows[-1][1], "fixture")
    window = select_window(history.snapshots, start_date=base.date(), generated_at=base+timedelta(days=15),
                           end_date=None)
    window = replace(window, end_state={"songs": [score(2, 82)]})
    expected = {}
    full = v2.compute_all_v2_from_userdata_records
    for row in window.window_snapshots:
        state = window.end_state if row is window.window_snapshots[-1] else row.state
        expected[row.observed_at.date()] = full(state["songs"], song_map=chart_map)
    tracked = Mock(wraps=full)
    monkeypatch.setattr(v2, "compute_all_v2_from_userdata_records", tracked)
    actual = list(daily_results(window, snapshot))
    assert len(actual) == len(expected)
    for timestamp, results in actual:
        assert sorted(results, key=lambda r: r.song_id) == sorted(expected[timestamp.date()], key=lambda r: r.song_id)
    assert sum(len(call.args[0]) for call in tracked.call_args_list) < 60
    # Raw states without replay hints serve as an independent full-rescore reference.
    plain = replace(window, window_snapshots=[replace(row, song_keys=None) for row in window.window_snapshots])
    assert performance.performance(rows[-1][1], window) == performance.performance(rows[-1][1], plain)


def test_template_reuse_never_reuses_player_pixels(tmp_path):
    directory = tmp_path / "taiko2026"
    directory.mkdir()
    path = directory / "song.png"
    Image.new("RGB", (5, 5), "red").save(path)
    first = layout.background(tmp_path, "song")
    first.putpixel((0, 0), (10, 20, 30, 255))
    assert layout.background(tmp_path, "song").getpixel((0, 0)) == (255, 0, 0, 255)
    Image.new("RGB", (6, 6), "blue").save(path)
    assert layout.background(tmp_path, "song").getpixel((0, 0)) == (0, 0, 255, 255)


def test_replay_inherits_unchanged_sections_and_resets_on_full():
    base = datetime(2026, 1, 1)
    rows = []
    for i in range(60):
        payload = {"_meta": {"full": i in (0, 59), "source": "wahlap"},
                   "songs": [{"song_no": 1, "level": 4, "stage_cnt": i + 1}]}
        if i == 0:
            payload.update(profile={"name": "a"}, achievement={"count": 1}, dojo={"scores": [1]})
        if i == 25:
            payload.update(profile={"name": "b"}, dojo={})
        rows.append((base + timedelta(days=i), payload))
    snapshots = rebuild_captured_history(rows, rows[-1][1], "fixture").snapshots
    assert len(snapshots) == 60
    assert snapshots[24].state["profile"] == {"name": "a"}
    assert snapshots[24].state["dojo"] == {"scores": [1]}
    assert snapshots[58].state["profile"] == {"name": "b"}
    assert snapshots[58].state["dojo"] == {}
    assert snapshots[58].state["achievement"] == {"count": 1}
    assert all(snapshots[-1].state[k] == {} for k in ("profile", "achievement", "dojo"))
