"""Chinese dan grade names and score update replies."""

DAN_GRADE_NAMES = {
    1: "五级",
    2: "四级",
    3: "三级",
    4: "二级",
    5: "一级",
    6: "初段",
    7: "二段",
    8: "三段",
    9: "四段",
    10: "五段",
    11: "六段",
    12: "七段",
    13: "八段",
    14: "九段",
    15: "十段",
    16: "玄人",
    17: "名人",
    18: "超人",
    19: "达人",
}


def _dojo_number(value) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 2:
        return int(value)
    return -1


def dojo_marks(dojo: dict) -> dict[int, int]:
    """Use the level list first, then normalized score rows for missing slots."""
    marks = {}
    scores = dojo.get("scores")
    if not isinstance(scores, list):
        scores = []
    for row in scores:
        if not isinstance(row, dict):
            continue
        grade = _dojo_number(row.get("dan_id"))
        mark = _dojo_number(row.get("level_mark"))
        if mark not in range(7):
            mark = _dojo_number(row.get("highscore_dan_result"))
        if grade in DAN_GRADE_NAMES and mark in range(7):
            marks[grade] = max(mark, marks.get(grade, 0))

    levels = dojo.get("levelList")
    if isinstance(levels, list):
        for grade, raw in enumerate(levels[:len(DAN_GRADE_NAMES)], start=1):
            mark = _dojo_number(raw)
            if mark in range(7):
                marks[grade] = mark
    return marks


def with_dan_promotion(message: str, result: dict) -> str:
    promotion = result.get("danPromotion")
    if not isinstance(promotion, dict):
        return message
    grade, gold = promotion.get("grade"), promotion.get("gold")
    if type(grade) is not int or grade not in DAN_GRADE_NAMES or type(gold) is not bool:
        return message
    qualification = "金合格" if gold else "合格"
    return f"{message}\n恭喜取得{DAN_GRADE_NAMES[grade]}{qualification}！"
