"""The Worker has no Bot working directory, including on a user's very first visit."""
from io import BytesIO

import pytest

from da2.ops import viewer_charts as charts


def test_installed_worker_uses_asset_root(monkeypatch, tmp_path):
    from taiko_bot.offline import viewer

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TAIKO_COMPUTE_ONLY", "1")
    monkeypatch.setenv("TAIKO_RUNTIME_ROOT", str(tmp_path / "installed"))
    monkeypatch.setattr(viewer, "compute_all_from_userdata", lambda user: [user])
    monkeypatch.setattr(viewer, "compute_recommendations_for_user", lambda user, **opts: [user])

    def image(scores, *, font_path, **opts):
        assert scores == ["123"]
        assert font_path == str(tmp_path / "installed/assets/fonts/DDFont.ttf")
        return BytesIO(b"generated")

    for name in ("generate_dim_top_image", "generate_top_N_image", "generate_recommend_image"):
        monkeypatch.setattr(viewer, name, image)
    for params in (["best", "20", "", "1"], ["best", "20", "stamina", "0"],
                   ["recommend", "20", "rating", "Rating"]):
        assert charts.render_chart(["123", *params]) == b"generated"


def test_empty_charts_explain_missing_inputs_and_propagate_other_errors(monkeypatch):
    from taiko_bot.offline import viewer

    monkeypatch.setattr(viewer, "compute_all_from_userdata", lambda user: [])
    monkeypatch.setattr(viewer, "generate_rating_trend_image", lambda user, **opts: None)
    monkeypatch.setattr(viewer, "compute_recommendations_for_user", lambda user, **opts: [])
    monkeypatch.setattr(charts, "_notice", lambda message: message)
    assert "历史成绩" in charts.render_chart(["123", "trend", "20", "30", "", "1", "0"])
    assert "录入" in charts.render_chart(["123", "best", "20", "stamina", "0"])
    assert "推荐" in charts.render_chart(["123", "recommend", "20", "rating", "Rating"])

    def cloud(user):
        raise ValueError("no_play_data" if user == "123" else "bad input")

    monkeypatch.setattr(viewer, "render_tcloud_image", cloud)
    assert "游玩次数" in charts.render_chart(["123", "cloud"])
    with pytest.raises(ValueError, match="bad input"):
        charts.render_chart(["124", "cloud"])
