"""Link an append-only correction to the original receipt it clarifies.

The original event id remains the reference on all past payouts. A precise
receipt has a single predecessor, so the existing player/event_key index
also lets an older period find it without searching the rest of history.
"""
import json

from taiko_bot.portfolio.acceptance import digest


def key(chart, kind, target, proof):
    expected = digest([chart, kind, target, proof['previous'], proof['publication']])
    if 'refines' not in proof:
        return expected
    prior = proof['refines']
    if type(prior) is not int or not prior:
        raise ValueError('无效的原始练习证据')
    proof['proof_key'] = expected
    return f'revision/{prior}'


def valid(row, detail):
    check = dict(detail)
    return (key(row['chart'], row['kind'], row['target_id'], check) == row['event_key']
            and check == detail)


def withdrawn_grade(conn, player, target, event_key):
    """Find the last withdrawal of this exact grade, only after a key collision.

    A reset can disprove an ordinary pass, temporarily orphaning a later
    genuine upgrade. The new proof has to follow a newly verified pass.
    Link it to the withdrawal and keep the payment on the original event.
    """
    previous = None
    last = None
    while True:
        row = conn.execute("SELECT id,kind,detail FROM practice_event WHERE player=? AND event_key=?",
                           (player, event_key)).fetchone()
        if row is None:
            return previous
        if last is not None and row['id'] <= last:
            return None
        last = row['id']
        if row['kind'] == 'correction':
            proof = json.loads(row['detail'])
            if (proof.get('attribution') != 'counter_reset' or proof.get('corrected') != 'gold'
                    or proof.get('refuted_target') != target):
                return None
            previous = row['id']
        elif row['kind'] == 'gold':
            previous = None
        else:
            return None
        event_key = 'revision/' + str(row['id'])


def matches(alias='e'):
    """Expose the exact growth_011 index predicate to both query planners."""
    return f"substr({alias}.event_key,1,9)='revision/'"


def successor(alias, field, *, before_cutoff=False):
    """Find one correction of this event or of an original paid slot."""
    # Calculate the key outside the RLS-protected inner scan. Keep its
    # prefix explicit for the partial index even before the first ANALYZE.
    cutoff = ' AND amended.observed_at<?' if before_cutoff else ''
    return f"""(SELECT amended.id FROM practice_event amended WHERE amended.player={alias}.player
        AND amended.chart={alias}.chart AND amended.id>{alias}.{field}
        AND {matches('amended')}
        AND amended.event_key=(SELECT 'revision/' || {alias}.{field}){cutoff} LIMIT 1)"""


def current(alias='e'):
    """Only use the latest proof in a projection. Never hide the historical ledger."""
    return f"""{alias}.kind<>'correction' AND CASE WHEN {alias}.kind IN
        ('play','goal','gold','growth-pb','growth-flag','growth-crown') THEN
        {successor(alias, 'id')} IS NULL ELSE TRUE END"""


def for_player(alias='e'):
    """Bulk read of one player. Bind the same player as the outer query.

    Check the indexed correction prefix once inside this statement's
    snapshot. A correction anywhere in this account, even outside the
    requested date or id range, requires the ordinary per-event check.
    """
    return f"""{alias}.kind<>'correction' AND CASE WHEN EXISTS(
        SELECT 1 FROM practice_event rev WHERE rev.player=? AND {matches('rev')})
        THEN ({current(alias)}) ELSE TRUE END"""


def retired(conn, player, ids):
    """Small, non-contiguous input, e.g. the contenders for a first memory."""
    ids = tuple(set(ids))
    if not ids:
        return set()
    rows = conn.execute(f"SELECT event_key FROM practice_event e WHERE player=? AND {matches()} AND event_key IN (" +
                        ','.join('?' for _ in ids) + ')', (player, *(f'revision/{i}' for i in ids)))
    return {int(row[0].partition('/')[2]) for row in rows}
