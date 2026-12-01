import pytest

from taiko_bot.dan_grades import with_dan_promotion
from taiko_bot.runtime.player.center.update_comparison import dan_promotion


def snapshot(marks, version="2026"):
    return {"dojo": {"version": version, "levelList": marks}}


@pytest.mark.parametrize(("old", "new", "line"), [
    (None, [-1] * 5 + ["01"], "恭喜取得初段合格！"),
    ([], [0, -1, None], ""),
    ([6], [6, 0, 3], "恭喜取得三级合格！"),
    ([1, 0], [4, 6], "恭喜取得四级金合格！"),
    ([3], [4], "恭喜取得五级金合格！"),
    ([1, 4], [4, 4], "恭喜取得五级金合格！"),
    ([0, 1], [4, 1], ""),
    ([1], [3], ""),
    ([4], [6], ""),
    ([6], [6], ""),
    ([0, 4], [1, 0], ""),
    ([], [0] * 18 + [6, 6], "恭喜取得达人金合格！"),
    ([], [7, "unknown", True], ""),
])
def test_update_message(old, new, line):
    promotion = dan_promotion(snapshot(old) if old is not None else None, snapshot(new))
    assert with_dan_promotion("更新成功！", {"danPromotion": promotion}) == (
        "更新成功！" + ("\n" + line if line else "")
    )


def test_new_dojo_version_has_its_own_first_pass():
    old = snapshot([0] * 15 + [4], "2025")
    assert dan_promotion(old, snapshot([])) is None
    assert dan_promotion(old, snapshot([1])) == {"grade": 1, "gold": False}
    assert dan_promotion(old, snapshot([1], "unknown")) is None
    assert dan_promotion(None, {"dojo": {"scores": 123}}) is None


def test_level_list_overrides_rows_and_missing_slots_use_score_fallback():
    dojo = {"version": "2026", "levelList": [0], "scores": [
        {"dan_id": 1, "level_mark": 5}, {"dan_id": "02", "highscore_dan_result": 2},
        {"dan_id": 20, "level_mark": 6},
    ]}
    assert dan_promotion(None, {"dojo": dojo}) == {"grade": 2, "gold": False}
    assert dan_promotion({"dojo": dojo}, {"dojo": dojo}) is None
