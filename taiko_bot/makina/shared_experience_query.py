"""Read-only, account-scoped seeks into Makina's immutable practice ledger."""
from .shared_experience_evidence import verify

# Fetch the issuing action only. Deferred deliveries can be inserted out
# of order, including two different batches within the same second.
# All joins include the player wherever the source table carries an owner.
RECEIPT_JOIN = """
    LEFT JOIN practice_target_exposure x ON x.target=t.id AND x.delivery=(
        SELECT MIN(z.delivery) FROM practice_target_exposure z WHERE z.target=t.id
        AND z.at=t.started_at AND z.action=json_extract(t.spec,'$.action.actionId'))
        AND x.action=json_extract(t.spec,'$.action.actionId')
    LEFT JOIN practice_delivery_sync d ON d.player=t.player AND d.delivery=x.delivery AND length(d.digest)=64
"""

_DETAILS = """
           COALESCE(t.started_at, o.started_at) AS started_at,
           COALESCE(t.baseline, o.baseline) AS baseline,
           t.spec AS frozen,t.status,t.legacy_id,t.goal_key,
           x.action AS sent_action,x.at AS sent_at,d.reason AS sync_reason,d.at AS sync_at,
           CASE WHEN e.target_id IS NOT NULL THEN (
               SELECT g.id FROM practice_event g
               WHERE g.player=e.player AND g.target_id=e.target_id AND g.kind='goal'
               ORDER BY g.id LIMIT 1) END AS initial_id
    FROM practice_event e
    LEFT JOIN practice_observation o ON e.target_id IS NULL AND o.player=e.player AND o.chart=e.chart
    LEFT JOIN practice_target t ON t.id=e.target_id AND t.player=e.player
    """ + RECEIPT_JOIN + """
    WHERE e.player=? AND """
_FACTS = 'SELECT e.*, ' + _DETAILS


def new_plays(conn, player, after_id):
    """Only new play facts from this settlement and one preceding chart endpoint each."""
    return conn.execute("""SELECT e.*, (
        SELECT prior.detail FROM practice_event prior
        WHERE prior.player=e.player AND prior.chart=e.chart AND prior.kind='play' AND prior.id<e.id
        ORDER BY prior.id DESC LIMIT 1) AS prior_detail, """ + _DETAILS +
        "e.id>? AND e.kind='play'", (player, after_id))


def long_challenges(conn, player, week):
    """Offline simulation only. Include the first dated pass, never a later gold."""
    rows = conn.execute(_FACTS + "e.reward_week=? AND e.kind='goal'", (player, week))
    valid = (verify(row) for row in rows)
    return tuple(sorted({f.target_id for f in valid if f and f.reward_week == week and f.days}))


def _initial_passes(conn, rows, grant, now):
    ids = {row['initial_id'] for row in rows if row['kind'] == 'gold' and row['initial_id'] is not None}
    if not ids:
        return {}
    query = _FACTS + 'e.id IN (' + ','.join('?' for _ in ids) + ')'
    initial = (verify(row, conn=conn, grant=grant, now=now) for row in conn.execute(query, (grant.player_id, *ids)))
    return {f.id: f for f in initial if f and f.kind == 'goal'}


def _ids(conn, selection):
    # Flattening dozens of seeks into the outer receipt joins can trigger
    # a huge PG join plan and JIT compile for a single 40-song page.
    # Compute the small, indexed set of IDs first, in the same snapshot.
    if getattr(conn, 'postgres', False):
        return 'e.id=ANY(ARRAY(' + selection + '))'
    return 'e.id IN (' + selection + ')'


def latest(conn, grant, now, limit, before, *, unseen=False):
    """Seek by the newest source ID of each (chart, publication), not a mutable list offset."""
    args = [grant.player_id]
    seek = ''
    if before is not None:
        seek = ' AND id<?'
        args.append(before)
    # The inner bound limits the work even if a batch has an unusual number
    # of goals on one chart. Never rank or group an entire player's history.
    # Already acknowledged anchors need no evidence replay on a repeat
    # home open. Review pages always recheck everything in their window.
    skip = (""" AND NOT EXISTS (SELECT 1 FROM makina_visit_event v WHERE v.player=r.player
               AND v.event_key=r.anchor_key)""" if unseen else '')
    # The home batch starts with the latest settlement. A score sync can also
    # re-observe many old attendance endpoints: don't let those rows push out the
    # only actual PB, nor a late record push out what was played last.
    priority = ("r.observed_at DESC,CASE WHEN r.kind='play' THEN 1 ELSE 0 END,"
                'COALESCE(r.occurred_at,r.interval_end,r.observed_at) DESC,' if unseen else '')
    # Omit seen anchors before taking the final eight, so one large sync
    # doesn't hide the rest. Project anchor_key within the *inner* bound.
    # With RLS, a concatenation in the anti-join can scan prior receipts.
    anchors = conn.execute("""
        SELECT r.chart,r.publication,r.id FROM (
            SELECT player,chart,publication,id,kind,observed_at,occurred_at,interval_end,'anchor/' || id AS anchor_key
            FROM practice_event WHERE player=?""" + seek + """
            ORDER BY id DESC LIMIT ?) r
        WHERE r.id=(
            SELECT newer.id FROM practice_event newer WHERE newer.player=r.player
              AND newer.chart=r.chart AND newer.publication=r.publication ORDER BY newer.id DESC LIMIT 1)"""
        + skip + " ORDER BY " + priority + " r.id DESC LIMIT ?",
        (*args, 12 * limit, limit))
    groups = {(chart, publication): cursor for chart, publication, cursor in anchors}
    if not groups:
        return {}
    # CROSS JOIN also pins SQLite to probe the publication index once per
    # requested pair instead of scanning the player's whole chart history.
    selectors = ('WITH sought(chart,pub) AS (VALUES ' + ','.join('(?,?)' for _ in groups) + ') '
                 'SELECT p.id FROM sought s CROSS JOIN practice_event p '
                 'WHERE p.player=? AND p.chart=s.chart AND p.publication=s.pub')
    args = [arg for chart, pub in groups for arg in (chart, pub)]
    rows = conn.execute(_FACTS + _ids(conn, selectors), (grant.player_id, *args, grant.player_id)).fetchall()
    passes = _initial_passes(conn, rows, grant, now)
    found = {cursor: {} for cursor in groups.values()}
    for row in rows:
        fact = verify(row, conn=conn, grant=grant, now=now, initial=passes.get(row['initial_id']))
        if fact:
            found[groups[row['chart'], row['publication']]][fact.id] = fact
    return {cursor: tuple(facts.values()) for cursor, facts in found.items() if facts}


def related(conn, grant, now, pairs):
    """A late repair can place the same breakthrough on opposite sides of a page cursor."""
    if not pairs:
        return
    probes = ' UNION ALL '.join(
        'SELECT id FROM (SELECT id FROM practice_event WHERE player=? AND chart=? AND kind=? '
        'ORDER BY id DESC LIMIT 12) picked' for _ in pairs)
    args = [arg for chart, kind in pairs for arg in (grant.player_id, chart, kind)]
    query = """SELECT e.*,(SELECT MAX(a.id) FROM practice_event a
                WHERE a.player=e.player AND a.chart=e.chart AND a.publication=e.publication) AS anchor,
             """ + _DETAILS + _ids(conn, probes)
    for row in conn.execute(query, (grant.player_id, *args)):
        if fact := verify(row, conn=conn, grant=grant, now=now):
            yield row['anchor'], fact


def context(conn, grant, now, charts):
    """Bound history probes by chart and cursor, even on years of the same song."""
    if not charts:
        return
    probes = (('play', 'DESC', 12), ('play', 'ASC', 1), ('growth-pb', 'DESC', 12))
    if getattr(conn, 'postgres', False):
        # Three indexed probes per chart with a constant-size plan. A
        # separate branch for every chart would multiply planning time.
        rows = ','.join('(?,?)' for _ in charts)
        args = [part for pair in charts.items() for part in pair]
        seeks = ' UNION ALL '.join(
            f"(SELECT id FROM practice_event WHERE player=? AND chart=s.chart AND kind='{kind}' "
            f"AND id<=s.last_id ORDER BY id {order} LIMIT {count})" for kind, order, count in probes)
        args.extend([grant.player_id] * len(probes))
        selection = (f'WITH sought(chart,last_id) AS (VALUES {rows}) '
                     f'SELECT p.id FROM sought s CROSS JOIN LATERAL ({seeks}) p')
    else:
        queries, args = [], []
        for chart, cursor in charts.items():
            for kind, order, count in probes:
                queries.append('SELECT id FROM (SELECT id FROM practice_event WHERE player=? AND chart=? '
                               f'AND kind=? AND id<=? ORDER BY id {order} LIMIT {count}) picked')
                args.extend((grant.player_id, chart, kind, cursor))
        selection = ' UNION ALL '.join(queries)
    query = _FACTS + _ids(conn, selection)
    for row in conn.execute(query, (grant.player_id, *args)):
        if fact := verify(row, conn=conn, grant=grant, now=now):
            yield fact


def score_targets(conn, player, keys):
    """Resolve only frozen score predicates actually referenced by the page."""
    if not keys:
        return ()
    return conn.execute("""
        SELECT t.*,x.action AS sent_action,x.at AS sent_at,d.reason AS sync_reason,d.at AS sync_at
        FROM practice_target t """ + RECEIPT_JOIN + """
        WHERE t.player=? AND t.goal_key IN (""" + ','.join('?' for _ in keys) + ')', (player, *keys))
