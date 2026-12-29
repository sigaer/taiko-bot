"""2026 calendar-year selection using the Viewer's observation and tie rules."""
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite

from taiko_bot.offline.annual_summary.aggregates import build_monthly_and_daily_activity
from taiko_bot.offline.annual_summary.corrections import reconcile_manual_corrections
from taiko_bot.offline.annual_summary.events import build_observation_events
from taiko_bot.offline.annual_summary.helpers import build_song_map, parse_datetime, safe_int
from taiko_bot.offline.annual_summary.snapshots import rebuild_captured_history, select_window
from taiko_bot.public_catalog_cache import load_public_json
from taiko_bot.runtime.paths import root
from taiko_bot.runtime.request_timing import phase
from .player import clean_record
from .performance import Finale, Performance, annual_results, performance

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
    ability: Performance = Performance()
    finale: Finale | None = None


def select_activity(inputs, current, account, now) -> Activity:
    """Replay one authorized history for all calendar-year pages."""
    if not inputs:
        return Activity(ability=performance(current))
    with phase("history.rebuild"):
        history = rebuild_captured_history(((t, clean_record(row)) for t, row in inputs), current, account)
    if not any(START <= row.observed_at.date() <= min(END, now.date()) for row in history.snapshots):
        return Activity(ability=performance(current))
    with phase("history.events"):
        window = select_window(history.snapshots, start_date=START, end_date=END, generated_at=now)
        events, _ = build_observation_events(window, start_date=START, effective_end_date=window.effective_end_date)
        events, window, _ = reconcile_manual_corrections(events, window, history)
    ability = performance(current, window)
    # A lifetime total cannot establish plays in the reporting year.
    if not any(event["type"] == "play_delta" for event in events):
        return Activity(ability=ability)
    with phase("annual.stats"):
        sections, finale = annual_results(window, events, START)
    favorite = sections["favoriteSong"]["data"]
    if not favorite:
        return Activity(ability=ability)
    song_no, level = favorite["songNo"], favorite["favoriteLevel"]
    record = build_song_map(window.end_state).get((song_no, level), {})
    pick = Favorite(song_no, level, favorite["playCount"], safe_int(record.get("high_score"), None),
                    parse_datetime(record.get("highscore_datetime")))
    monthly = sections["monthlyFavorites"]["data"]
    calendar = sections["calendarActivity"]["data"]
    if monthly is None:
        # Retain sparse but dated observations on the flights and calendar pages.
        monthly, calendar = build_monthly_and_daily_activity(events, {})
    if not monthly:
        return Activity(pick, ability=ability, finale=finale)
    months = [Month()] * 12
    for row in monthly:
        months[int(row["month"][-2:]) - 1] = Month(row["playCount"], row["song"]["songNo"])
    return Activity(pick, tuple(months), calendar, ability, finale)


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
