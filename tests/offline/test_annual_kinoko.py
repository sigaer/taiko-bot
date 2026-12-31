"""Kinoko history and the automatic post-import current snapshot have different roles."""
from datetime import date, datetime

import pytest

from taiko_bot.offline.annual_summary.aggregates import build_monthly_and_daily_activity
from taiko_bot.offline.annual_summary.events import build_observation_events
from taiko_bot.offline.annual_summary.snapshots import rebuild_captured_history, select_window


def observation(month, plays, **meta):
    day = date(2026, month, 1)
    return datetime.combine(day, datetime.max.time()), {
        "_meta": {"full": True, **meta},
        "songs": [{"song_no": 101, "level": 4, "stage_cnt": plays,
                   "update_datetime": f"{day} 15:00:00"}],
    }


def replay(*, legacy_account=None, **summary):
    account = {"source": "wahlap", "source_account": "fixture"}
    rows = [
        observation(1, 1, source_account=legacy_account),
        observation(2, 3, full=False),
        observation(3, 4, **account, imported_via="kinoko-history"),
        observation(4, 7, full=False),
        observation(5, 10, **{"source": "kinoko-history-current", "source_account": "fixture", **summary}),
        observation(6, 11, source="kinoko-history-current", source_account="fixture"),
        observation(7, 12, source="manual-score", source_account="fixture"),
        observation(8, 13, **account),
    ]
    return rebuild_captured_history(rows, rows[-1][1], "fixture")


def test_kinoko_summary_preserves_legacy_dates_without_counting_import_or_manual_edits():
    history = replay()
    assert [s.source for s in history.snapshots] == [
        "wahlap", "wahlap", "wahlap", "wahlap", "kinoko-history-current",
        "kinoko-history-current", "manual-score", "wahlap",
    ]
    start, end = date(2026, 1, 1), date(2026, 12, 31)
    window = select_window(history.snapshots, start_date=start, end_date=end, generated_at=datetime(2026, 12, 31))
    events, _ = build_observation_events(window, start_date=start, effective_end_date=end)
    monthly, calendar = build_monthly_and_daily_activity(events, {})
    assert [(r["month"], r["playCount"]) for r in monthly] == [
        ("2026-02", 2), ("2026-03", 1), ("2026-04", 3),
    ]
    assert calendar["activeDays"] == 3
    assert sum(e["delta"]["playCount"] for e in events if e["type"] == "play_delta") == 6


@pytest.mark.parametrize("summary", [
    {"source_account": "other"}, {"source_account": None}, {"merge_topology": ["fixture", "other"]},
    {"legacy_account": "other"}, {"full": False}, {"source": "hiroba"}, {"source": "merged-bind"}, {"source": "kinoko-import"},
])
def test_unverified_or_mixed_history_still_blocks_inference(summary):
    assert replay(**summary).snapshots[0].source == "unknown"


def test_current_account_proof_changes_offline_identity_even_for_an_out_of_window_import(tmp_path):
    import json
    from taiko_bot.offline.annual_summary.service import build_annual_result

    (tmp_path / "fixture").mkdir()
    songs = tmp_path / "songs.json"
    songs.write_text("[]")
    for timestamp, row in [
        observation(1, 1), observation(2, 3),
        observation(10, 10, source="kinoko-history-current", source_account="fixture"),
    ]:
        path = tmp_path / "fixture" / timestamp.strftime("data_%Y%m%d_%H%M%S_%f.json")
        path.write_text(json.dumps(row))

    def report(account):
        current = observation(11, 12, source="wahlap", source_account=account)[1]
        (tmp_path / "fixturedata.json").write_text(json.dumps(current))
        version = dict(key="annual_2026", startDate="2026-01-01", endDate="2026-09-30",
                       timezone="Asia/Shanghai", reportRevision="test")
        return build_annual_result("fixture", version, userdata_dir=tmp_path, song_data_path=songs,
                                   rating_path=None, generated_at=datetime(2026, 12, 31))

    unverified = report("other")
    verified = report("fixture")
    assert unverified["summary"]["summaryId"] != verified["summary"]["summaryId"]
    assert unverified["events"][0]["representativeDate"] is None
    assert verified["events"][0]["representativeDate"] == "2026-02-01"
