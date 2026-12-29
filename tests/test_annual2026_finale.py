"""Synthetic V2 day selection and annual ticket presentation."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from PIL import Image, ImageFont

from taiko_bot.runtime.player.center.annual2026 import charts, performance, poster


def test_trend_last_per_day_filters_repeats_and_radar_uses_current(monkeypatch):
    v2 = performance.v2
    snapshot = SimpleNamespace(song_map={})
    load = Mock(return_value=snapshot)
    monkeypatch.setattr(performance, "load_v2_snapshot", load)
    monkeypatch.setattr(v2, "compute_all_v2_from_userdata_records", lambda rows, song_map: rows)

    def compute(rows, n, **kwargs):
        assert n == 20 and kwargs["snapshot"] is snapshot
        return dict.fromkeys(v2.V2_DIM_COLUMNS, rows[0])

    monkeypatch.setattr(v2, "compute_dim_topN_means_v2", compute)
    snapshots = [SimpleNamespace(observed_at=datetime(2026, 1, day, h), state={"songs": [score]})
                 for day, h, score in [(1, 1, 1), (1, 2, 2), (2, 3, 2), (3, 1, 3)]]
    window = SimpleNamespace(window_snapshots=snapshots, end_state={"songs": [4]})
    result = performance.performance({"songs": [5]}, window)
    load.assert_called_once()
    assert [(day.day, values["体力"]) for day, values in result.trend] == [(1, 2), (3, 4)]
    assert result.dimensions == dict.fromkeys(v2.V2_DIM_COLUMNS, 5)
    assert list(result.dimensions) == ["体力", "手速", "爆发", "精度", "节奏", "复合"]
    assert performance.performance({"songs": []}) == performance.Performance()


def test_poster_uses_dan_not_gate_and_counts_unique_songs_and_clears():
    profile = {"profile": {"gameCostume": {"got_dan_max": 16}}}
    final = performance.Finale("测试", dict(playCount=1234, uniqueSongs=17, currentClearCharts=19),
                               {}, None, 0, 8.126)
    activity = SimpleNamespace(finale=final, calendar=dict(activeDays=35))
    assert poster._stats(profile, activity) == (
        ("活跃时段", "00–01"), ("鼓众坐标", "玄人 · 8.13"), ("游玩记录", "1,234"),
        ("陪伴天数", "35天"), ("鼓点记录", "17"), ("已经通关", "19"),
    )


def test_transparent_charts_only_use_six_axes_and_link_to_fixed_pages(tmp_path, monkeypatch):
    layers = tmp_path / "taiko2026"
    layers.mkdir()
    for n in (7, 8):
        Image.new("RGB", (1600, 900), "#c5dfff").save(layers / f"page-{n}.png")
    labels = []
    monkeypatch.setattr(charts, "_field", lambda page, text, *a, **kw: labels.append(text))
    font = ImageFont.truetype("DejaVuSans.ttf", 80)
    values = dict.fromkeys(charts.DIMS, 7.5)
    values.update(复合=8.26, 综合Rating=14.0)
    day = datetime(2026, 10, 1).date()
    trend = charts.trend_page(tmp_path, [(day, values)], font)
    assert not any("Rating" in item for item in labels)
    assert labels[-12::2] == [f"{values[key]:.2f}" for key in charts.DIMS]
    assert labels[-11::2] == list(charts.DIMS)
    assert trend.getpixel((240, 264)) == trend.getpixel((0, 0))
    radar = charts.ability_page(tmp_path, values, font, font)
    assert labels[-2:] == ["最擅长的维度", "复合"]
    assert "8.26" in labels and "14.00" not in labels
    for page, suffix in [(trend, charts.TAKEOFF), (radar, "wec.html")]:
        tile = page.crop((1355, 570, 1519, 742)).convert("RGB")
        assert cv2.QRCodeDetector().detectAndDecode(np.array(tile))[0] == (
            "https://viewer.sakura-bot.cn/qqbot-cache/taiko/26/" + suffix
        )


def test_title_translation_covers_viewer_model():
    from taiko_bot.offline.annual_summary.finaltitle_model import FINAL_TITLE_KEYS
    from taiko_bot.runtime.player.center.annual2026.titles import TITLES
    assert set(TITLES) == set(FINAL_TITLE_KEYS)
