"""2026 calendar-year selection using the Viewer's observation and tie rules."""
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite

from taiko_bot.offline.annual_summary.aggregates import build_favorite_song, build_monthly_and_daily_activity
from taiko_bot.offline.annual_summary.corrections import reconcile_manual_corrections
from taiko_bot.offline.annual_summary.events import build_observation_events
from taiko_bot.offline.annual_summary.helpers import build_song_map, parse_datetime, safe_int
from taiko_bot.offline.annual_summary.snapshots import rebuild_captured_history, select_window
from taiko_bot.public_catalog_cache import load_public_json
from taiko_bot.runtime.paths import root

START = date(2026, 1, 1)
END = date(2026, 12, 31)


@dataclass(frozen=True)
class Favorite:
    song_no: int
    level: int
    plays: int
    score: int | None
    scored_at: datetime | None


@dataclass(frozen=True)
class Month:
    plays: int = 0
    song_no: int | None = None


@dataclass(frozen=True)
class Activity:
    favorite: Favorite | None = None
    months: tuple[Month, ...] = ()
    calendar: dict | None = None


def select_activity(inputs, current, account, now) -> Activity:
    """Replay history once for the annual song, monthly flights and daily calendar."""
    if not inputs:
        return Activity()
    history = rebuild_captured_history(inputs, current, account)
    if not any(START <= row.observed_at.date() <= min(END, now.date()) for row in history.snapshots):
        return Activity()
    window = select_window(history.snapshots, start_date=START, end_date=END, generated_at=now)
    events, _ = build_observation_events(window, start_date=START, effective_end_date=window.effective_end_date)
    events, window, _ = reconcile_manual_corrections(events, window, history)
    # An archive total alone cannot establish how many plays took place in 2026.
    favorite = build_favorite_song("version_observed", events, window.end_state, {},
                                   partial_start=window.partial_start)["data"]
    if not favorite:
        return Activity()
    song_no, level = favorite["songNo"], favorite["favoriteLevel"]
    record = build_song_map(window.end_state).get((song_no, level), {})
    pick = Favorite(song_no, level, favorite["playCount"], safe_int(record.get("high_score"), None),
                    parse_datetime(record.get("highscore_datetime")))
    monthly, calendar = build_monthly_and_daily_activity(events, {})
    if not monthly:
        return Activity(pick)
    months = [Month()] * 12
    for row in monthly:
        months[int(row["month"][-2:]) - 1] = Month(row["playCount"], row["song"]["songNo"])
    return Activity(pick, tuple(months), calendar)


def duration_seconds(song):
    # Match the catalog submission, never a fuzzy song title or a demo's length.
    ids = set(song.get("ourtaiko_ids") or ())
    nijiiro = str(song.get("nijiiro_id") or "")
    fallback = None
    for entry in load_public_json(root() / "songs/ourtaiko_charts.json"):
        seconds = entry.get("duration")
        if not isinstance(seconds, (float, int)) or not isfinite(seconds) or seconds <= 0:
            continue
        if entry.get("id") in ids:
            return seconds
        if nijiiro and str(entry.get("nijiiroId")) == nijiiro:
            fallback = seconds
    return fallback


def _units(value):
    if 0 < value < 0.01:
        return "不到0.01"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def details(favorite, seconds):
    count = f"{favorite.plays}次"
    if seconds:
        count += f"，相当于看了{_units(favorite.plays * seconds / (86 * 60))}遍《牛来》"
    return (
        str(favorite.score) if favorite.score is not None else "暂无记录",
        count,
        favorite.scored_at.strftime("%Y年%m月%d日") if favorite.scored_at else "暂无记录",
        f"相当于买了{_units(favorite.plays / 388)}对官私",
    )
