"""Count verified charts and unambiguous Shanghai days at each elapsed anniversary."""
from datetime import datetime, timedelta

from . import memories, practice_revision
from .reward_weeks import SHANGHAI


def totals(conn, player, days):
    """The first supported date for each chart or day suffices for every later cutoff."""
    dates = sorted(set(days))
    if not dates:
        return {}
    bounds = [at + 86400 for at in dates]
    # A play spanning midnight can count as a chart by its upper bound
    # without proving attendance on either date. Exact clocks take precedence.
    query = f"""WITH boundary(at) AS (VALUES {','.join('(?)' for _ in bounds)}),
        plays AS (
            SELECT chart, COALESCE(occurred_at,interval_end) AS last_at,
                   CASE WHEN {memories.SAME_DAY} THEN {memories.DAY_NUMBER} END AS played_day
            FROM practice_event e WHERE player=? AND kind='play'
            AND COALESCE(occurred_at,interval_end)<? AND {practice_revision.for_player()}
        ), firsts AS (
            SELECT MIN(last_at) AS stamp, 1 AS new_chart FROM plays GROUP BY chart
            UNION ALL
            SELECT MIN(last_at), 0 FROM plays WHERE played_day IS NOT NULL GROUP BY played_day
        )
        SELECT at, SUM(new_chart), SUM(1-new_chart)
        FROM boundary LEFT JOIN firsts ON stamp<at GROUP BY at"""
    return {end - 86400: dict(charts=charts or None, practice_days=count or None)
            for end, charts, count in conn.execute(query, (*bounds, player, bounds[-1], player))}


def collect(album, progress, origin):
    """30 days, 100 days and each year since Makina's first record of this player."""
    conn, player = album.conn, album.player
    met = origin.at
    start, today = (datetime.fromtimestamp(t, SHANGHAI).date() for t in (met, album.now))
    marks = [(f'met/{n}', start + timedelta(days=n), dict(together_days=n)) for n in (30, 100)]
    marks += [(f'year/{n}', memories.anniversary(start, n), dict(years=n)) for n in range(1, today.year - start.year + 1)]
    # Re-date the same cards when an earlier delivery was acknowledged late.
    # Recount all affected cutoffs together and preserve numbers and favorites.
    marker = [met, origin.kind, origin.missing]
    changed = progress.get('met') != marker
    earlier = changed and progress['days'] and (progress.get('met') or [None])[0] != met
    progress['met'] = marker
    if earlier:
        album.load([''])
    pending = [(key, memories.midnight(day), facts) for key, day, facts in marks
               if day <= today and (earlier or key not in progress['days'])]
    counts = totals(conn, player, (at for _, at, _ in pending))
    for key, at, facts in pending:
        detail = dict(facts, tags=['day'], start_at=met, **counts[at])
        if key in progress['days']:
            row = next((r for r in album.rows[''] if r.key == key), None)
            if row:
                album.update(row, 'day', (at, None, None), {**row.detail, **detail}, at)
                continue
        else:
            progress['days'].append(key)
        album.insert(key, 'day', '', (at, None, None), detail, at)
    return changed
