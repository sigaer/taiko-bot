"""First confirmed completion of the current list, at calendar-day precision."""
from datetime import datetime
import json

from . import practice_revision
from .reward_weeks import SHANGHAI, week_start


def _undated(conn, player, chart, start):
    """A positive interval entirely after addition can establish attendance."""
    row = conn.execute(
        "SELECT interval_end FROM practice_event e WHERE player=? AND chart=? AND kind='play' AND observed_at>? "
        "AND occurred_at IS NULL AND interval_start>=? AND interval_end>=interval_start AND "
        + practice_revision.current() + " LIMIT 1", (player, chart, start, start)).fetchone()
    return row[0] if row else None


def _same_day(conn, player, chart, start, end, clocks):
    """Keep the original day key if this exact clock was the first eligible play.

    A same-day list is already dated. Only retain the source timestamp on
    an isolated play with no earlier possible interval in this short window.
    """
    if not clocks or any(detail.get('delta') != 1 for _, detail in clocks):
        return start, end
    earlier = conn.execute(
        "SELECT 1 FROM practice_event e WHERE player=? AND chart=? AND kind='play' AND observed_at>? "
        "AND occurred_at IS NULL AND interval_end>=? AND interval_start<? AND interval_end>=interval_start "
        "AND (reward_week IS NULL OR reward_week=?) AND " + practice_revision.current() + " LIMIT 1",
        (player, chart, start, start, end, week_start(end))).fetchone()
    return (start if earlier else end), end


def _bounds(conn, player, chart, start, end):
    rows = conn.execute(
        "SELECT interval_start,detail FROM practice_event e WHERE player=? AND chart=? AND kind='play' "
        "AND observed_at>? AND occurred_at=? AND " + practice_revision.current(), (player, chart, start, end))
    clocks = [(previous, json.loads(raw)) for previous, raw in rows]
    day = datetime.fromtimestamp(end, SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0)
    midnight = int(day.timestamp())
    if start >= midnight:
        return _same_day(conn, player, chart, start, end, clocks)
    # Only a play before midnight could change the day on this page.
    # An interval straddling addition can widen the uncertainty but
    # cannot establish attendance on its own.
    lower, upper = conn.execute(
        "SELECT MIN(interval_start),MIN(CASE WHEN interval_start>=? THEN interval_end END) "
        "FROM practice_event e WHERE player=? AND chart=? AND kind='play' AND observed_at>? "
        "AND occurred_at IS NULL AND interval_end>=? AND interval_start<? AND interval_end>=interval_start "
        "AND (reward_week IS NULL OR reward_week BETWEEN ? AND ?) AND " + practice_revision.current(),
        (start, player, chart, start, start, midnight, week_start(start), week_start(midnight - 1))).fetchone()
    first = midnight if lower is None else max(start, lower)
    last = end if upper is None else min(end, upper)
    # A last-play clock can locate the latest of several attempts, while
    # the first could be anywhere since the previous source observation.
    for previous, detail in clocks:
        if (detail.get('delta') or 0) > 1 or detail.get('evidence') == 'latest_play_only':
            first = min(first, max(start, previous or start))
    return first, last


def bounds(conn, player):
    """The last chart's first attempt is bounded by the maxima of the chart bounds."""
    # Avoid counting years of plays on a favourite every time a different
    # entry is still open. A single index probe yields the earliest exact
    # play per chart. Complete the evidence only once all entries qualify.
    rows = conn.execute(f"""SELECT c.chart,c.added_at,(
        SELECT e.occurred_at FROM practice_event e WHERE e.player=c.player AND e.chart=c.chart AND e.kind='play'
          AND e.observed_at>c.added_at AND e.occurred_at>=c.added_at AND {practice_revision.current()}
          ORDER BY e.occurred_at LIMIT 1)
        FROM practice_checklist c WHERE c.player=?""", (player,)).fetchall()
    if not rows:
        return None
    confirmed = []
    for chart, start, at in rows:
        if at is None:
            at = _undated(conn, player, chart, start)
            if at is None:
                return None
        confirmed.append((chart, start, at))
    times = [_bounds(conn, player, *entry) for entry in confirmed]
    return max(low for low, _ in times), max(high for _, high in times)
