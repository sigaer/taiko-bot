"""Synthetic daily counts, dot layouts and the exact page-six scan payload."""
from datetime import date
from io import BytesIO

import cv2
import numpy as np
from PIL import Image, ImageFont

from taiko_bot.offline.annual_summary.aggregates import build_monthly_and_daily_activity, build_time_sections
from taiko_bot.runtime.player.center.annual2026 import calendar


def test_observed_dates_match_viewer_and_continue_across_months():
    def event(day, count, song=1):
        return {"type": "play_delta", "songNo": song, "level": 4, "delta": {"playCount": count},
                "timePrecision": "batch_last_play_proxy", "representativeDate": day,
                "representativeAt": f"{day}T12:00:00+08:00"}

    events = [event("2026-02-01", 1), event("2026-01-30", 3), event("2026-01-31", 2),
              event("2026-01-31", 5, 2), event("2026-02-03", 1),
              dict(event("2026-02-02", 50), timePrecision="interval_only")]
    monthly, activity = build_monthly_and_daily_activity(events, {})
    viewer = build_time_sections(events, {}, start_date=date(2026, 1, 1),
                                 effective_end_date=date(2026, 12, 31), time_eligible=True)
    assert activity == viewer["calendarActivity"]["data"]
    assert monthly == viewer["monthlyFavorites"]["data"]
    assert [month["playCount"] for month in monthly] == [10, 2]
    assert activity["activeDays"] == 4
    assert activity["maxPlayCount"] == 7
    assert activity["longestStreak"] == 3
    assert (activity["streakStart"], activity["streakEnd"]) == ("2026-01-30", "2026-02-01")


def test_monday_first_dates_empty_days_and_sixth_week():
    grid = calendar._month_grid(2026, 3, {"2026-03-01": 1, "2026-03-31": 10}, 10)
    # March starts on Sunday and ends on a Tuesday in row six.
    assert grid.getpixel((110, 10))[3] == grid.getpixel((50, 110))[3] == 0
    assert grid.getpixel((10, 30))[3] == 255
    assert grid.getpixel((30, 110))[1] < grid.getpixel((130, 10))[1] < grid.getpixel((10, 30))[1]
    assert grid.getpixel((37, 110))[3] > grid.getpixel((137, 10))[3]
    for month in range(1, 13):
        tile = calendar._month_grid(2026, month, {}, 0)
        count = sum(tile.getpixel((x, y))[3] > 0 for x in range(10, 140, 20) for y in range(10, 120, 20))
        assert count == (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]


def test_calendar_summary_and_compressed_qr(tmp_path, monkeypatch):
    (tmp_path / "taiko2026").mkdir()
    Image.new("RGB", (1600, 900), "#c5dfff").save(tmp_path / "taiko2026/calendar.png")
    font = ImageFont.truetype("DejaVuSans.ttf", 72)
    labels = []
    monkeypatch.setattr(calendar, "_field", lambda page, text, *a, **k: labels.append(text))
    data = {"days": [{"date": "2026-12-31", "playCount": 3}], "activeDays": 1,
            "maxPlayCount": 3, "longestStreak": 1}
    page = calendar.calendar_page(tmp_path, data, font, font)
    assert labels == [f"{m}月" for m in range(1, 13)] + ["有1天留下了鼓声，最长连续敲响了1天"]
    buf = BytesIO()
    page.convert("RGB").save(buf, "JPEG", quality=75)
    qr = Image.open(buf).crop((1355, 570, 1519, 742))
    assert cv2.QRCodeDetector().detectAndDecode(np.array(qr))[0] == (
        "感谢Rating组365天日日夜夜的无私奉献\nhttps://net.ourtaiko.org/"
    )
