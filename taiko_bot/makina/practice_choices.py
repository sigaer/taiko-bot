"""Choosing a chart from one's verified play history. No target or reward is created here."""
from collections import Counter

from . import practice_revision, shared_experience
from .release_calendar import ANCHOR
from .shared_experience_evidence import verify
from .shared_experience_query import _FACTS


def verified(conn, grant, now, ids):
    """Recheck the original play by id even on a repeated click or an old letter."""
    ids = tuple(set(ids))
    if not ids or now < ANCHOR:
        return {}
    query = _FACTS + "e.kind='play' AND e.id IN (" + ','.join('?' for _ in ids) + ')'
    return {row['id']: row['chart'] for row in conn.execute(query, (grant.player_id, *ids))
            if verify(row, conn=conn, grant=grant, now=now)}


def shortcut(conn, grant, item):
    """Only a displayed, verified self-selected play can supply the one-click action."""
    from .checklist import LIMIT
    if not item or not item.self_chosen or not item.play_id or item.play_id <= 0:
        return None
    if item.chart not in grant.eligible or item.chart in grant.ambiguous_charts:
        return None
    charts = {row[0] for row in conn.execute(
        'SELECT chart FROM practice_checklist WHERE player=? LIMIT ?', (grant.player_id, LIMIT))}
    if item.chart in charts:
        return 'listed'
    return 'full' if len(charts) >= LIMIT else item.play_id


def choices(conn, grant, now, catalog, page):
    """Recent observations, not a ranking by play date. One pointer per distinct chart."""
    update = {'wahlap': 'taikoupdate', 'hiroba': '更新hiroba'}.get(grant.source)
    result = dict(self_page=page, active=now >= ANCHOR, update=update, rows=[])
    if not result['active'] or not update:
        return result
    recent = [item for item in shared_experience.recent(conn, grant, now, limit=24)
              if item.play_id and item.chart in catalog]
    if not recent:
        result['has_history'] = bool(conn.execute(
            "SELECT 1 FROM practice_event e WHERE player=? AND kind='play' AND " + practice_revision.current() +
            " LIMIT 1", (grant.player_id,)).fetchone())
        return result
    listed = {row[0] for row in conn.execute('SELECT chart FROM practice_checklist WHERE player=?',
                                             (grant.player_id,))}
    multiple = Counter(item.chart for item in recent)
    latest = {}
    for item in recent:
        latest.setdefault(item.chart, item)
    for item in latest.values():
        result['rows'].append(dict(chart=item.chart, play=item.play_id, repeated=multiple[item.chart] > 1,
                                   pb=item.pb_delta, first=item.first_play, crown=item.crown,
                                   at=item.occurred_at,
                                   listed=item.chart in listed, independent=item.self_chosen))
    return result
