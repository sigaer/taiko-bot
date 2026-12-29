"""Boarding pass fields, using the same B20 distribution as the Viewer report."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
from math import isfinite

from taiko_bot.dan_grades import dojo_marks
from taiko_bot.runtime.paths import root
from taiko_bot.runtime.request_timing import measured
from .player import profile_fields

GATES = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三", "十四")


@dataclass(frozen=True)
class Ticket:
    name: str
    number: str
    date: str
    time: str
    gate: str
    seat: str
    qualification: tuple[int, int] | None = None


def _number(raw):
    if isinstance(raw, (int, str)) and str(raw).isdecimal() and len(str(raw)) <= 2:
        return int(raw)
    return 0


def grade_and_mark(data):
    costume = profile_fields(data)["gameCostume"]
    badge = costume.get("dan_name")
    badge = badge if isinstance(badge, dict) else {}
    highest = _number(costume.get("got_dan_max"))
    displayed = _number(badge.get("grade")) or highest
    # The highest earned grade is independent of the badge display switch.
    marks = dojo_marks(data["dojo"] if isinstance(data.get("dojo"), dict) else {})
    earned = [highest, displayed, *(g for g, mark in marks.items() if mark > 0)]
    grade = max((g for g in earned if 6 <= g <= 19), default=0)
    if not grade:
        return 0, None
    # Never borrow a mark from a lower grade, or override an explicit failed attempt.
    mark = marks.get(grade)
    if mark is None and displayed == grade:
        mark = _number(badge.get("level"))
    return grade, mark if mark in range(1, 7) else None


def _dan(data):
    grade, mark = grade_and_mark(data)
    gate = GATES[grade - 6] if grade else "待定"
    return gate, (grade, mark) if mark else None


def gate_for(data):
    return _dan(data)[0]


def annual_top_percent(rating: float, ratings: list[float]) -> Decimal:
    """Mirror annual-summary/ratings.ts, including mid-ranks and topPercent.toFixed(2)."""
    if len(ratings) < 20 or any(not isfinite(r) or r <= 0 for r in ratings):
        raise ValueError("Unavailable annual rating distribution")
    rounded = round(rating, 4)
    higher = sum(value > rounded for value in ratings)
    tied = ratings.count(rounded)
    mid_rank = higher + 1 + max(0, tied - 1) / 2
    top = Decimal.from_float(mid_rank / len(ratings) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return min(Decimal(100), top)


def seat_for(top_percent) -> str:
    # Integer hundredths keep .05, .10, ... on their exact boundaries.
    whole, fraction = divmod(int(Decimal(str(top_percent)) * 100), 100)
    return f"{whole}{'ABCDEFGHIJKLMNOPQRST'[fraction // 5]}"


@measured("rating.b20")
def player_seat(songs):
    from ..b30_support import score_calculator as calculator

    if not songs:
        return "待定"
    results = calculator.compute_all_from_userdata_records(
        songs, json_path=root() / "songs/rating_structured_with_ids.json"
    )
    rating = calculator.aggregate_topN_value(results, "AI_rating", 20) if results else 0
    if not isfinite(rating) or rating <= 0:
        return "待定"
    try:
        distribution = json.loads((root() / "annual-ratings/distribution.json").read_bytes())
        return seat_for(annual_top_percent(rating, distribution["ratings"]))
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        # A missing or invalid distribution gives no defensible percentile.
        return "待定"


def ticket(data, number: int, now: datetime) -> Ticket:
    name = profile_fields(data)["gameCostume"]["mydon_name"]
    if not name:
        raise MissingProfile
    gate, qualification = _dan(data)
    return Ticket(name, f"{number:05d}", now.strftime("%Y%m%d"), now.strftime("%H.%M"),
                  gate, player_seat(data.get("songs")), qualification)


class MissingProfile(Exception):
    """The authorized account hasn't uploaded a usable player profile yet."""
