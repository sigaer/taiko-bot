"""Read-only, account-scoped seeks into Makina's immutable practice ledger."""
from collections import defaultdict

from .shared_experience_evidence import verify
from . import evidence, practice_revision
from .reward_weeks import WEEK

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
                 AND (e.kind<>'gold' OR g.id<e.id)
               ORDER BY g.id DESC LIMIT 1) END AS initial_id
    FROM practice_event e
    LEFT JOIN practice_observation o ON e.target_id IS NULL AND o.player=e.player AND o.chart=e.chart
    LEFT JOIN practice_target t ON t.id=e.target_id AND t.player=e.player
    """ + RECEIPT_JOIN + """
    WHERE e.player=? AND """ + practice_revision.current() + " AND "
_FACTS = 'SELECT e.*, ' + _DETAILS

# The play and PB paths do not accept a target id. Old observations can
# still supply their original baseline, but they never need goal receipts.
_PERSONAL = '''SELECT e.*, o.started_at, o.baseline, NULL AS initial_id FROM practice_event e
    LEFT JOIN practice_observation o ON o.player=e.player AND o.chart=e.chart
    WHERE e.player=? AND e.target_id IS NULL AND ''' + practice_revision.current() + ' AND '


def _seeks(player, charts, probes, columns):
    """Use actual chart constants in bounded requests, even on a very skewed account.

    With a correlated chart parameter PostgreSQL can assume every song
    holds most of the account's history. ORDER BY id LIMIT then repeatedly
    scans the primary key. Concrete predicates expose each chart's own
    selectivity. Limit the number of branches and the size of the plan.
    """
    queries, args = [], []
    for chart, cursor in charts.items():
        for kind, order, count in probes:
            queries.append(f'SELECT {columns} FROM (SELECT {columns} FROM practice_event p WHERE player=? AND chart=? '
                           f"AND kind=? AND id<=? AND {practice_revision.current('p')} ORDER BY id {order} LIMIT {count}) picked")
            args.extend((player, chart, kind, cursor))
        if len(queries) >= 30:
            yield ' UNION ALL '.join(queries), args
            queries, args = [], []
    if queries:
        yield ' UNION ALL '.join(queries), args


def _batch_ids(conn, player, charts, probes):
    """Use a short index-only read for a wide batch with few plays per chart.

    The unordered probe has a sentinel row. If it is hit we discard the
    whole probe and seek the exact endpoints instead, including on a
    single very active chart. No ranking or sorting of unbounded history.
    """
    if not 6 <= len(charts) <= 128:
        return None
    budget = 25 * len(charts)
    kinds = tuple(sorted({kind for kind, _, _ in probes}))
    rows = conn.execute(f"""SELECT chart,kind,id FROM practice_event p
          WHERE player=? AND chart IN ({','.join('?' for _ in charts)})
            AND kind IN ({','.join('?' for _ in kinds)}) AND id<=? AND {practice_revision.current('p')} LIMIT ?""",
          (player, *charts, *kinds, max(charts.values()), budget + 1)).fetchall()
    if len(rows) > budget:
        return None
    history = defaultdict(list)
    for chart, kind, number in rows:
        if number <= charts[chart]:
            history[chart, kind].append(number)
    result = set()
    for chart in charts:
        for kind, order, count in probes:
            ids = sorted(history.get((chart, kind), ()), reverse=order == 'DESC')
            result.update(ids[:count])
    return result


def _history(conn, player, charts, probes, columns):
    ids = _batch_ids(conn, player, charts, probes)
    if ids is None:
        yield from _seeks(player, charts, probes, columns)
        return
    ids = sorted(ids)
    for start in range(0, len(ids), 400):
        group = ids[start:start + 400]
        yield (f"SELECT {columns} FROM practice_event WHERE player=? AND id IN (" +
               ','.join('?' for _ in group) + ')'), (player, *group)


def new_plays(conn, player, after_id):
    """New facts, in append order. Seek each chart's preceding endpoint just once."""
    rows = conn.execute(_PERSONAL + "e.id>? AND e.kind='play' ORDER BY e.id", (player, after_id)).fetchall()
    prior = {}
    charts = {row['chart']: after_id for row in rows}
    for query, args in _history(conn, player, charts, (('play', 'DESC', 1),), 'chart,detail'):
        prior.update(conn.execute(query, args))
    for row in rows:
        yield dict(row, prior_detail=prior.get(row['chart']))
        prior[row['chart']] = row['detail']


def unresolved(conn, player, facts):
    """Only the known prefix of a chart survives a possible hidden reset.

    Event ids can arrive out of order. Compare the verified publication
    sequences, including later changes made while the same gap is open.
    """
    if not conn.execute('SELECT 1 FROM practice_evidence_gap WHERE player=? LIMIT 1', (player,)).fetchone():
        return frozenset()
    facts = tuple(facts)
    charts = {fact.chart for fact in facts}
    if not charts:
        return frozenset()
    marks = ','.join('?' for _ in charts)
    limits = dict(conn.execute('SELECT chart,MIN(end_sequence) FROM practice_evidence_gap '
                               f'WHERE player=? AND chart IN ({marks}) GROUP BY chart', (player, *charts)))
    return frozenset(f.id for f in facts if f.chart in limits and f.current['sequence'] >= limits[f.chart])


def earlier_weeks(conn, grant, now, item, needed):
    """Find witnesses to a one-off practice remark, only for the selected current play.

    Keep the probe bounded even for one song with years of attempts. Week
    rows (including those beyond the slot cap) are fallback pointers for
    very dense play. No week, award or other projection is itself a proof.
    """
    player, chart, week = grant.player_id, item.chart, item.play_week
    recent = conn.execute(
        "SELECT reward_week,id FROM practice_event WHERE player=? AND chart=? AND kind='play' "
        "AND id<? ORDER BY id DESC LIMIT 64", (player, chart, item.play_id)).fetchall()
    candidates = {}
    for prior, number in recent:
        if type(prior) is int and prior < week:
            candidates.setdefault(prior, number)
    if len(recent) == 64 and len(candidates) < needed:
        weeks = tuple(week - i * WEEK for i in range(1, 53))
        for prior, number in conn.execute(
                'SELECT week,event_id FROM weekly_reward_opportunity WHERE player=? AND chart=? '
                'AND event_id<? AND week IN (' + ','.join('?' for _ in weeks) + ')',
                (player, chart, item.play_id, *weeks)):
            candidates.setdefault(prior, number)
    if len(candidates) < needed:
        return ()
    # Allow a few superseded or inaccessible endpoints, without replaying
    # a whole account. The lower bound may be reached on a later visit.
    ids = [item.play_id, *(candidates[w] for w in sorted(candidates, reverse=True)[:2 * needed])]
    # A durable endpoint can be eligible for settlement while an earlier
    # Publication is missing. Hold the remark until the gap is resolved:
    # the missing step could reveal a counter reset.
    if conn.execute('SELECT 1 FROM practice_evidence_gap WHERE player=? AND chart=? LIMIT 1',
                    (player, chart)).fetchone():
        return ()
    rows = conn.execute(_PERSONAL + "e.chart=? AND e.kind='play' AND e.id IN (" +
                        ','.join('?' for _ in ids) + ')', (player, chart, *ids))
    facts = {fact.id: fact for row in rows if (fact := verify(row, conn=conn, grant=grant, now=now))}
    latest = facts.get(item.play_id)
    if not latest or latest.reward_week != week:
        return ()
    stages = {latest.current['record']['stage_cnt']}
    support = []
    for prior in sorted(candidates, reverse=True):
        fact = facts.get(candidates[prior])
        if (not fact or fact.reward_week != prior or not evidence._same_player(fact.current, latest.current)
                or fact.current['sequence'] >= latest.current['sequence']
                or fact.current['record']['stage_cnt'] in stages):
            continue
        stages.add(fact.current['record']['stage_cnt'])
        support.append(fact.id)
        if len(support) == needed:
            return tuple(support)
    return ()


def long_challenges(conn, player, week):
    """Include the first dated pass, independently of the grade's own reward week."""
    rows = conn.execute(_FACTS + "e.reward_week=? AND e.kind='goal'", (player, week))
    valid = (verify(row) for row in rows)
    return tuple(sorted({f.target_id for f in valid if f and f.pass_week == week and f.days}))


def _initial_passes(conn, rows, grant, now, *, archive=False):
    ids = {row['initial_id'] for row in rows if row['kind'] == 'gold' and row['initial_id'] is not None}
    if not ids:
        return {}
    query = _FACTS + 'e.id IN (' + ','.join('?' for _ in ids) + ')'
    initial = (verify(row, conn=conn, grant=grant, now=now, archive=archive) for row in conn.execute(query, (grant.player_id, *ids)))
    return {f.id: f for f in initial if f and f.kind == 'goal'}


def _ids(conn, selection):
    # Flattening dozens of seeks into the outer receipt joins can trigger
    # a huge PG join plan and JIT compile for a single 40-song page.
    # Compute the small, indexed set of IDs first, in the same snapshot.
    if getattr(conn, 'postgres', False):
        return 'e.id=ANY(ARRAY(' + selection + '))'
    return 'e.id IN (' + selection + ')'


def _anchors(conn, player, limit, before, unseen):
    """Take one head per publication in the bounded scan, before filtering seen heads.

    Without a cursor the newest row of every group is necessarily in the
    window. For older pages also exclude groups straddling that cursor.
    Repeating a maximum-id query for every row can devolve into a full
    scan per row on a newly active account with stale PG statistics.
    """
    seek, overlap, skip = '', '', ''
    args = [player]
    if before is not None:
        seek = ' AND id<?'
        args.append(before)
    args.append(12 * limit)
    if before is not None:
        # Seek one later sibling by (player, chart, publication, id). An
        # unordered anti-join may rescan the whole player per group before
        # PG has statistics on the first few publications.
        overlap = f""" AND (SELECT 1 FROM practice_event p WHERE p.player=?
                       AND p.chart=r.chart AND p.publication=r.publication AND p.id>=?
                       AND {practice_revision.current('p')} ORDER BY p.id LIMIT 1) IS NULL"""
        args.extend((player, before))
    if unseen:
        skip = """ AND (SELECT 1 FROM makina_visit_event v WHERE v.player=r.player
                    AND v.event_key=r.anchor_key LIMIT 1) IS NULL"""
    # In the latest batch, a dated milestone takes priority over its
    # attendance. Never let already seen anchors occupy the final limit.
    priority = ("r.observed_at DESC,CASE WHEN r.kind='play' THEN 1 ELSE 0 END,"
                'COALESCE(r.occurred_at,r.interval_end,r.observed_at) DESC,' if unseen else '')
    return conn.execute("""
        SELECT r.chart,r.publication,r.id FROM (
            SELECT w.*, 'anchor/' || w.id AS anchor_key,
                   ROW_NUMBER() OVER (PARTITION BY w.chart,w.publication ORDER BY w.id DESC) AS ordinal
            FROM (
                SELECT player,chart,publication,id,kind,observed_at,occurred_at,interval_end
                FROM practice_event n WHERE player=?""" + seek + " AND " + practice_revision.current('n') + """
                ORDER BY id DESC LIMIT ?) w
        ) r WHERE r.ordinal=1""" + overlap + skip + " ORDER BY " + priority + " r.id DESC LIMIT ?",
        (*args, limit))


def _published(conn, player, groups):
    # CROSS JOIN also pins SQLite to probe the publication index once per
    # requested pair instead of scanning the player's whole chart history.
    sought = 'WITH sought(chart,pub) AS (VALUES ' + ','.join('(?,?)' for _ in groups) + ') '
    join = ' FROM sought s CROSS JOIN practice_event p WHERE p.player=? AND p.chart=s.chart AND p.publication=s.pub'
    args = [arg for chart, pub in groups for arg in (chart, pub)] + [player]
    if not getattr(conn, 'postgres', False):
        return conn.execute(_FACTS + _ids(conn, sought + 'SELECT p.id' + join), (player, *args)).fetchall()
    # Under PG's RLS plans, a personal page still paid for exposure, goal
    # and receipt joins. Check *every* sibling in the same snapshot. A play
    # or an amendment can be the latest row of a signed achievement.
    items = conn.execute(sought + 'SELECT p.id,p.target_id,p.kind' + join + ' LIMIT 1025', args).fetchall()
    if not items:
        return []
    if len(items) > 1024:  # atypical aliases or repairs, keep the original server-side array
        return conn.execute(_FACTS + _ids(conn, sought + 'SELECT p.id' + join), (player, *args)).fetchall()
    personal = all(target is None and kind not in ('goal', 'gold') for _, target, kind in items)
    query = (_PERSONAL if personal else _FACTS) + 'e.id IN (' + ','.join('?' for _ in items) + ')'
    return conn.execute(query, (player, *(row[0] for row in items))).fetchall()


def latest(conn, grant, now, limit, before, *, unseen=False, archive=False):
    """Seek by the newest source ID of each (chart, publication), not a mutable list offset."""
    groups = {(chart, publication): cursor
              for chart, publication, cursor in _anchors(conn, grant.player_id, limit, before, unseen)}
    return publications(conn, grant, now, groups, archive=archive)


def publications(conn, grant, now, groups, *, archive=False):
    """Read and verify these groups, with each one's requested cursor."""
    if not groups:
        return {}
    rows = _published(conn, grant.player_id, groups)
    passes = _initial_passes(conn, rows, grant, now, archive=archive)
    found = {cursor: {} for cursor in groups.values()}
    for row in rows:
        fact = verify(row, conn=conn, grant=grant, now=now, archive=archive, initial=passes.get(row['initial_id']))
        if fact:
            found[groups[row['chart'], row['publication']]][fact.id] = fact
    return {cursor: tuple(facts.values()) for cursor, facts in found.items() if facts}


def related(conn, grant, now, pairs, *, archive=False):
    """A late repair can place the same breakthrough on opposite sides of a page cursor."""
    if not pairs:
        return
    probes = ' UNION ALL '.join(
        'SELECT id FROM (SELECT id FROM practice_event p WHERE player=? AND chart=? AND kind=? AND '
        + practice_revision.current('p') + ' ORDER BY id DESC LIMIT 12) picked' for _ in pairs)
    args = [arg for chart, kind in pairs for arg in (grant.player_id, chart, kind)]
    query = """SELECT e.*,(SELECT MAX(a.id) FROM practice_event a
                WHERE a.player=e.player AND a.chart=e.chart AND a.publication=e.publication AND
                """ + practice_revision.current('a') + """) AS anchor,
             """ + _DETAILS + _ids(conn, probes)
    for row in conn.execute(query, (grant.player_id, *args)):
        if fact := verify(row, conn=conn, grant=grant, now=now, archive=archive):
            yield row['anchor'], fact


def context(conn, grant, now, charts, *, archive=False, verified=None):
    """Bound history probes by chart and cursor, even on years of the same song."""
    if not charts:
        return
    probes = (('play', 'DESC', 12), ('play', 'ASC', 1), ('growth-pb', 'DESC', 12))
    for selection, args in _history(conn, grant.player_id, charts, probes, 'id'):
        query = _PERSONAL + _ids(conn, selection)
        for row in conn.execute(query, (grant.player_id, *args)):
            # Only exact immutable ids just verified under this grant, in
            # this page's snapshot. No observation is reused across requests.
            if verified and row['id'] in verified:
                yield verified[row['id']]
            elif fact := verify(row, conn=conn, grant=grant, now=now, archive=archive):
                yield fact


def score_targets(conn, player, keys):
    """Resolve only frozen score predicates actually referenced by the page."""
    if not keys:
        return ()
    return conn.execute("""
        SELECT t.*,x.action AS sent_action,x.at AS sent_at,d.reason AS sync_reason,d.at AS sync_at
        FROM practice_target t """ + RECEIPT_JOIN + """
        WHERE t.player=? AND t.goal_key IN (""" + ','.join('?' for _ in keys) + ')', (player, *keys))
