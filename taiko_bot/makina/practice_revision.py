"""Link an append-only correction to the original receipt it clarifies.

The original event id remains the reference on all past payouts. A precise
receipt has a single predecessor, so the existing player/event_key index
also lets an older period find it without searching the rest of history.
"""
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


def current(alias='e'):
    """Only use the latest proof in a projection. Never hide the historical ledger."""
    # The scalar probe avoids hashing a whole history. Compute the key
    # outside the RLS-protected inner scan: a concatenation in its filter
    # can force PostgreSQL to walk every later PB on the same chart.
    return f"""{alias}.kind<>'correction' AND CASE WHEN {alias}.kind IN
        ('play','goal','gold','growth-pb','growth-flag','growth-crown') THEN (
        SELECT amended.id FROM practice_event amended WHERE amended.player={alias}.player
        AND amended.chart={alias}.chart AND amended.id>{alias}.id
        AND amended.event_key=(SELECT 'revision/' || {alias}.id) LIMIT 1) IS NULL ELSE TRUE END"""


def retired(conn, player, ids):
    """Small, non-contiguous input, e.g. the contenders for a first memory."""
    ids = tuple(set(ids))
    if not ids:
        return set()
    rows = conn.execute("SELECT event_key FROM practice_event WHERE player=? AND event_key IN (" +
                        ','.join('?' for _ in ids) + ')', (player, *(f'revision/{i}' for i in ids)))
    return {int(row[0].partition('/')[2]) for row in rows}
