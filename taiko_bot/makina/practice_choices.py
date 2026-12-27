"""Choosing a chart from one's verified play history. No target or reward is created here."""
from collections import Counter

from . import practice_revision, shared_experience
from .release_calendar import ANCHOR
from .shared_experience_evidence import verify
from .shared_experience_query import _FACTS, unresolved


def verified(conn, grant, now, ids):
    """Recheck the original play by id even on a repeated click or an old letter."""
    ids = tuple(set(ids))
    if not ids or now < ANCHOR:
        return {}
    query = _FACTS + "e.kind='play' AND e.id IN (" + ','.join('?' for _ in ids) + ')'
    facts = [fact for row in conn.execute(query, (grant.player_id, *ids))
             if (fact := verify(row, conn=conn, grant=grant, now=now))]
    pending = unresolved(conn, grant.player_id, facts) if facts else frozenset()
    return {fact.id: fact.chart for fact in facts if fact.id not in pending}


def shortcut(conn, grant, item, now):
    """Only a displayed, verified self-selected play can supply the one-click action."""
    from .checklist import LIMIT, selections
    if not item or item.pending_history or not item.self_chosen or not item.play_id or item.play_id <= 0:
        return None
    if item.chart not in grant.eligible or item.chart in grant.ambiguous_charts:
        return None
    charts, stale = selections(conn, grant, now, (item.chart,))
    if item.chart in stale:
        return item.play_id
    if item.chart in charts:
        return 'listed'
    return 'full' if len(charts) >= LIMIT else item.play_id


def choices(conn, grant, now, catalog, page):
    """Recent observations, not a ranking by play date. One pointer per distinct chart."""
    update = {'wahlap': 'taikoupdate', 'hiroba': '更新hiroba'}.get(grant.source)
    result = dict(self_page=page, active=now >= ANCHOR, update=update, rows=[])
    if not result['active'] or not update:
        return result
    recent = [item for item in shared_experience.recent(conn, grant, now, limit=24, check_gaps=True)
              if item.play_id and not item.pending_history and item.chart in catalog]
    if not recent:
        result['has_history'] = bool(conn.execute(
            "SELECT 1 FROM practice_event e WHERE player=? AND kind='play' AND " + practice_revision.current() +
            " LIMIT 1", (grant.player_id,)).fetchone())
        return result
    from .checklist import selections
    listed, stale = selections(conn, grant, now, (item.chart for item in recent))
    multiple = Counter(item.chart for item in recent)
    latest = {}
    for item in recent:
        latest.setdefault(item.chart, item)
    for item in latest.values():
        result['rows'].append(dict(chart=item.chart, play=item.play_id, repeated=multiple[item.chart] > 1,
                                   pb=item.pb_delta, first=item.first_play, crown=item.crown,
                                   at=item.occurred_at,
                                   listed=item.chart in listed and item.chart not in stale, independent=item.self_chosen))
    return result
