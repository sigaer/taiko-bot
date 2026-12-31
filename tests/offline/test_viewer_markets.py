"""Synthetic rosters and score partitions only; no service credentials or live DB."""
import json

import pytest

from taiko_bot import regional_progress as progress
from taiko_bot.viewer_presentation import viewer_scope, local


def overseas(song_id, asia=0, korea=0, accepted=True):
    proof = {"source": "https://taiko.wiki/api/song", "snapshot_sha256": "a" * 64,
             "status": "available_candidate", "freshness": "cache", "levels": {"4": 8, "5": 10},
             "matches": [{"accepted": accepted, "isDeleted": 0, "isAsiaBanned": asia, "isKrBanned": korea}]}
    return {"id": song_id, "song_name": "Test", "shelf_status": 1, "level_4": 4,
            "arcade_availability": {"overseas": proof}}


def test_one_regional_selection_for_progress_recommendations_and_goals(tmp_path, monkeypatch):
    from taiko_bot.offline import chart_availability as roster
    from taiko_bot.runtime.player.center.progress_support import progress_catalog as host
    path = tmp_path / "song_data.json"
    monkeypatch.setattr(host, "SONG_DATA_PATH", path)
    path.write_text(json.dumps([overseas(1), overseas(2, 1), overseas(3, 0, 1), overseas(4, None),
                                overseas(5, accepted=False), overseas(6, False)]))
    path.with_name("song_data_raw.json").write_text('[{"id":1,"shelf_status":1}]')
    for region, ids in [("jp", {1, 2, 3, 4, 6}), ("asia", {1, 3}), ("kr", {1})]:
        with viewer_scope("recommendation-tool", region, "ja") as catalog:
            assert local("简体", "日本語") == "日本語"
            assert set(catalog.songs) == ids == roster.load_on_shelf_song_ids(path)
            assert host.load_star_progress_chart_keys() == roster.load_cn_available_chart_keys(path)
            assert catalog.charts == {(n, d) for n in ids for d in [4, 5]}
            assert catalog.songs[1]["level_4"] == 8
            with pytest.raises(ValueError):
                with viewer_scope("chart", "../kr", "ja"):
                    pass
        assert local("简体", "日本語") == "简体"
        assert progress.scoped_catalog(path) is None
        assert not roster.load_cn_available_chart_keys(path)


@pytest.mark.parametrize("number", ["000000000123", "123", "980000000000000001"])
def test_renderers_and_recommendations_keep_opaque_player_ids(number, monkeypatch):
    from da2.ops import viewer_charts, compute_worker
    from taiko_bot.offline import viewer, growth_compute, recommendation_intelligence as recommend

    def read(player, **kwargs):
        assert player == number
        return {"partition": player}
    monkeypatch.setattr(viewer, "render_b30_image", read)
    monkeypatch.setattr(viewer, "render_tcloud_image", read)
    monkeypatch.setattr(viewer, "render_star_progress_image_bytes", lambda player, star, page: read(player))
    monkeypatch.setattr(growth_compute, "compute_growth", read)
    monkeypatch.setattr(recommend, "compute_all_from_userdata", read)
    monkeypatch.setattr(recommend.application_recommendation, "project_player_rating",
                        lambda context: context.rating_results)
    monkeypatch.setattr(recommend, "compute_recommendations_for_user", read)
    monkeypatch.setattr(recommend, "project_ordinary_recommendations", lambda rows, basis: rows)
    monkeypatch.setattr(viewer, "compute_recommendations_for_user", read)
    expected = {"partition": number}
    assert viewer_charts.render_chart([number, "best", "30", "", "0"]) == expected
    assert viewer_charts.render_chart([number, "cloud"]) == expected
    assert viewer_charts.recommendation_tool([number, "20", "rating", "rating", "0"]) == expected
    assert compute_worker.render([number, "star", "1", "10"]) == expected
    args = ["growth", "--user", number, "--data-mode", "FULL_HISTORY", "--limit", "3"]
    assert json.loads(compute_worker.compute("growth", args)) == expected
    assert recommend.build_player_rating_intelligence(number) == expected
    assert recommend.build_ordinary_recommendation_intelligence(number) == expected


def test_invalid_partitions_are_rejected():
    from da2.ops.viewer_charts import player_id
    for number in ("", "000000000000", "123/4", "-10", "1.2", "１２", "9" * 26):
        with pytest.raises(ValueError):
            player_id(number)


def test_image_text_is_request_local_and_preserves_song_and_dimension_keys(monkeypatch):
    from da2.ops import viewer_charts
    from taiko_application.dani.common import _metric_display_text
    from taiko_application.presentation import viewer_render
    from taiko_bot.offline import viewer
    from taiko_bot.runtime.player.center.b30_support.b30_render import _format_update_date
    from taiko_bot.viewer_presentation import dimension_label

    rows = [{"song_name": "节奏处理"}]
    monkeypatch.setattr(viewer, "compute_recommendations_for_user", lambda *a, **kw: rows)
    monkeypatch.setattr(viewer, "generate_recommend_image", lambda values, **kw: (values, kw))
    args = ["000000000123", "recommend", "20", "rhythm", "节奏处理"]
    assert not viewer_render()
    with viewer_scope("chart", "cn", "ja"):
        assert viewer_render()
        assert dimension_label("节奏处理") == "リズム処理"
        assert _format_update_date(None) == "更新日不明"
        assert _metric_display_text("drumroll", 5, 9, has_entry=True).startswith("連打")
        actual, image = viewer_charts.render_chart(args)
        assert actual is rows and actual[0]["song_name"] == "节奏处理"
        assert image["title"] == "おすすめ曲" and "リズム処理" in image["subtitle"]
        assert progress.RegionalCatalog("kr", {}, set()).label == "韓国"
        with viewer_scope("chart", "cn", "zh"):
            assert "节奏处理" in viewer_charts.render_chart(args)[1]["subtitle"]
            assert _format_update_date(None) == "更新于未知"
        assert dimension_label("节奏处理") == "リズム処理"
    assert not viewer_render() and dimension_label("节奏处理") == "节奏处理"


def test_japanese_progress_empty_status_is_isolated(monkeypatch):
    from taiko_bot.runtime.player.center.progress_support import render
    monkeypatch.setattr(render, "_render_simple_notice", lambda text, *a, **kw: text)
    monkeypatch.setattr(render, "query_progress_items_by_star", lambda *a, **kw: [])
    monkeypatch.setattr(render, "progress_region_label", lambda: "日本")
    def empty():
        return render.render_star_progress_image_bytes("000000000123", 10, userdata={"songs": []})
    with viewer_scope("chart", "cn", "ja"):
        assert "おに・裏" in empty()
    assert "单人鬼" in empty()
