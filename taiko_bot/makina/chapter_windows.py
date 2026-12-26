"""Reuse a closed year's authenticated input for the seasons entirely inside it.

A crossing season keeps its own indexed read. Only the current enclosing
window is held, only while writing its summaries in this one transaction.
"""
from . import practice_revision
from .reward_weeks import week_start


_SELECT = """SELECT e.id,e.chart,e.kind,e.target_id,e.publication,e.occurred_at,e.interval_start,e.interval_end,
    e.reward_week,e.spec,t.started_at,
    CASE WHEN e.kind IN ('goal','gold','growth-pb','growth-crown') OR e.occurred_at IS NULL THEN e.detail END AS detail,
    CASE WHEN e.reward_week IS NULL THEN e.observed_at END AS observed_at
    FROM practice_event e LEFT JOIN practice_target t ON t.id=e.target_id AND t.player=e.player
    WHERE e.player=? AND """


def _floor(start):
    return week_start(start) if start else 0


def read(conn, player, start, end):
    """Two disjoint ranges. An undated play may be observed long after the window."""
    select = _SELECT + practice_revision.for_player() + ' AND '
    result = conn.execute(select + 'e.reward_week>=? AND e.reward_week<? UNION ALL ' + select +
                          'e.reward_week IS NULL AND e.observed_at>=? AND e.interval_start<?',
                          (player, player, _floor(start), end, player, player, start, end))
    return sorted(result, key=lambda row: row[0])


def _within(rows, start, end):
    """Reproduce both SQL ranges. The summary still clips the individual facts."""
    first = _floor(start)
    for row in rows:
        week = row['reward_week']
        if week is not None:
            if first <= week < end:
                yield row
        elif row['observed_at'] >= start and row['interval_start'] < end:
            yield row


def together(conn, player, periods):
    """Visit earlier years first, even if changing their old primary keys."""
    pending = sorted(periods, key=lambda p: (p[2], -p[3]), reverse=True)
    while pending:
        current = pending.pop()
        start, end = current[2:]
        rows = read(conn, player, start, end)
        yield current, rows
        while pending and pending[-1][3] <= end:
            inner = pending.pop()
            yield inner, _within(rows, *inner[2:])
        del rows
