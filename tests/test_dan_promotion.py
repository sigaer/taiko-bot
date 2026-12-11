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
    ([1, 4], [4, 4], ""),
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


@pytest.mark.parametrize("red", [1, 2, 3])
@pytest.mark.parametrize("gold", [4, 5, 6])
def test_ninth_dan_only_congratulates_highest_grade_gold_upgrade(red, gold):
    before = [-1] * 19
    before[10] = red  # 六段
    before[13] = red  # 九段
    after = before.copy()
    after[10] = gold
    assert dan_promotion(snapshot(before), snapshot(after)) is None

    after[13] = gold
    assert dan_promotion(snapshot(before), snapshot(after)) == {"grade": 14, "gold": True}

    after[14] = 1  # 十段 takes precedence over lower gold upgrades.
    assert dan_promotion(snapshot(before), snapshot(after)) == {"grade": 15, "gold": False}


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
