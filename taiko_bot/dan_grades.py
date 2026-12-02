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


def with_dan_promotion(message: str, result: dict) -> str:
    promotion = result.get("danPromotion")
    if not isinstance(promotion, dict):
        return message
    grade, gold = promotion.get("grade"), promotion.get("gold")
    if type(grade) is not int or grade not in DAN_GRADE_NAMES or type(gold) is not bool:
        return message
    qualification = "金合格" if gold else "合格"
    return f"{message}\n恭喜取得{DAN_GRADE_NAMES[grade]}{qualification}！"
