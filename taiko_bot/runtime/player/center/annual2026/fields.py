"""Boarding pass fields, using the same B20 distribution as the Viewer report."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
from math import isfinite

from taiko_bot.dan_grades import dojo_marks
from taiko_bot.runtime.paths import root

GATES = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三", "十四")


@dataclass(frozen=True)
class Ticket:
    name: str
    number: str
    date: str
    time: str
    gate: str
    seat: str


def gate_for(data):
    costume = (data.get("profile") or {}).get("gameCostume") or {}
    badge = costume.get("dan_name") or {}
    # The highest earned grade is independent of the badge display switch.
    earned = [g for g, mark in dojo_marks(data.get("dojo") or {}).items() if mark > 0]
    for raw in (costume.get("got_dan_max"), badge.get("grade") if isinstance(badge, dict) else None):
        if isinstance(raw, (int, str)) and str(raw).isdecimal() and len(str(raw)) <= 2:
            earned.append(int(raw))
    grade = max((g for g in earned if 6 <= g <= 19), default=0)
    return GATES[grade - 6] if grade else "待定"


def annual_percentile(rating: float, ratings: list[float]) -> Decimal:
    """Mirror annual-summary/ratings.ts, including mid-ranks and topPercent.toFixed(2)."""
    if len(ratings) < 20 or any(not isfinite(r) or r <= 0 for r in ratings):
        raise ValueError("Unavailable annual rating distribution")
    rounded = round(rating, 4)
    higher = sum(value > rounded for value in ratings)
    tied = ratings.count(rounded)
    mid_rank = higher + 1 + max(0, tied - 1) / 2
    top = Decimal.from_float(mid_rank / len(ratings) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return max(Decimal(0), Decimal(100) - top)


def seat_for(percentile) -> str:
    # Integer hundredths keep .05, .10, ... on their exact boundaries.
    whole, fraction = divmod(int(Decimal(str(percentile)) * 100), 100)
    return f"{whole}{'ABCDEFGHIJKLMNOPQRST'[fraction // 5]}"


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
    distribution = json.loads((root() / "annual-ratings/distribution.json").read_bytes())
    return seat_for(annual_percentile(rating, distribution["ratings"]))


def ticket(data, number: int, now: datetime) -> Ticket:
    profile = data.get("profile") or {}
    costume = profile.get("gameCostume") or {}
    name = costume.get("mydon_name") or profile.get("mydon_name")
    if not isinstance(name, str) or not name.strip():
        raise MissingProfile
    name = " ".join(name.split())
    return Ticket(name, f"{number:05d}", now.strftime("%Y%m%d"), now.strftime("%H.%M"),
                  gate_for(data), player_seat(data.get("songs")))


class MissingProfile(Exception):
    """The authorized account hasn't uploaded a usable player profile yet."""
