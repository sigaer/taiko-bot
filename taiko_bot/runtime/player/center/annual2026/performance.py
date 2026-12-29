"""B20 and Viewer calculations from the same annual history as the ticket."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from math import isfinite

from taiko_bot.offline.annual_summary.aggregates import build_overview
from taiko_bot.offline.annual_summary.dan_state import read_dan_state
from taiko_bot.offline.annual_summary.finaltitle import compute_final_title
from taiko_bot.offline.annual_summary.service import _profile_card, _time_coverage, build_annual_sections
from taiko_bot.public_catalog_cache import song_index
from taiko_bot.runtime.paths import root
from taiko_bot.runtime.request_timing import measured
from ..b30_support import taikob_v2 as v2
from ..taikob_v2_data import V2DataSourceError, load_v2_snapshot
from ..trend_support.score_calculator import _filter_unchanged_trend_points
from .titles import TITLES


@dataclass(frozen=True)
class Performance:
    trend: tuple = ()
    dimensions: dict | None = None


@measured("rating.v2")
def performance(current, window=None):
    """One V2 catalog revision for every daily Top20 and the current radar."""
    try:
        snapshot = load_v2_snapshot()
    except (OSError, V2DataSourceError):
        return Performance()

    def dimensions(state):
        records = state.get("songs") or []
        results = v2.compute_all_v2_from_userdata_records(records, song_map=snapshot.song_map)
        if not results:
            return None
        values = v2.compute_dim_topN_means_v2(results, 20, snapshot=snapshot)
        if all(isinstance(values.get(k), (float, int)) and isfinite(values[k]) and values[k] >= 0
               for k in v2.V2_DIM_COLUMNS):
            return values
        return None

    daily = {}
    if window:
        for row in window.window_snapshots:
            daily[row.observed_at.date()] = row
    points = []
    for row in daily.values():
        state = window.end_state if row is window.window_snapshots[-1] else row.state
        values = dimensions(state)
        if values:
            points.append((row.observed_at, values, 0.0))
    kept = _filter_unchanged_trend_points(points, v2.V2_DIM_COLUMNS)
    return Performance(tuple((dt.date(), values) for dt, values, _ in kept), dimensions(current))


@dataclass(frozen=True)
class Finale:
    title: str
    overview: dict
    pound: dict
    high_score: dict | None
    hour: int | None
    rating: float | None


def annual_results(window, events, start):
    """Use Viewer selection, coverage, candidate and final-title rules with calendar-year bounds."""
    mode = "version_observed"
    songs = root() / "songs"
    coverage = _time_coverage(events)
    sections, achievements = build_annual_sections(
        mode, events, window, song_index(songs / "song_data.json"),
        songs / "rating_structured_with_ids.json", start, coverage,
    )
    overview = build_overview(mode, events, window.end_state, partial_start=window.partial_start)
    summary = {
        "mode": mode, "overview": overview, "sections": sections, "achievements": achievements,
        "profileCard": _profile_card(window.end_state),
        "period": {"activeDays": coverage["activeDays"] if coverage["eligible"] else None,
                   "totalDays": (window.effective_end_date - start).days + 1},
    }
    decision = compute_final_title(
        summary, dan_state=read_dan_state(window.end_state),
        snapshots=((s.observed_at, s.state) for s in window.window_snapshots),
        start_at=datetime.combine(start, time.min),
        end_at=datetime.combine(window.effective_end_date + timedelta(days=1), time.min),
    )
    finale = Finale(
        TITLES[decision.title_key], overview["data"], sections["pound"]["data"],
        sections["highScore"]["data"], (sections["timeOfDay"]["data"] or {}).get("favoriteHour"),
        (sections["ratingRank"]["data"] or {}).get("rating"),
    )
    return sections, finale
