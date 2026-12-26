"""Locate a player's first acknowledged sheet. Never infer delivery from target creation order.

Delivery numbers repeat across players, whereas target IDs are unique in the run.
Keep only the IDs of one sheet in the rebuildable progress index. Always read the
date, ownership and contents from the original receipt and exposures.
"""
from . import progress_buckets


_CONFIRMED = """ FROM practice_delivery_sync d CROSS JOIN practice_target_exposure e
    CROSS JOIN practice_target t WHERE d.player=? AND d.delivery>0 AND e.delivery=d.delivery
    AND e.at>0 AND e.at<=d.at AND length(d.digest)=64 AND d.reason='synchronized'
    AND t.id=e.target AND t.player=d.player AND t.legacy_id IS NULL """

# A point lookup by both keys avoids reading every player's sheet No. 1.
DATE = 'SELECT e.at' + _CONFIRMED + 'AND d.delivery=? AND e.target=? LIMIT 1'


def reference(conn, player):
    """Watermark zero is the beginning of the batch reader's delivery stream."""
    first = conn.execute('SELECT d.delivery' + _CONFIRMED + 'ORDER BY d.delivery LIMIT 1', (player,)).fetchone()
    if not first:
        return {}
    rows = conn.execute('SELECT DISTINCT e.target' + _CONFIRMED + 'AND d.delivery=? ORDER BY e.target',
                        (player, first[0]))
    return dict(delivery=first[0], targets=[row[0] for row in rows])


def read(conn, player):
    row = conn.execute("SELECT value FROM makina_progress WHERE player=? AND kind='account' AND name='delivery'",
                       (player,)).fetchone()
    if row:
        try:
            return progress_buckets.unpack(player, 'account', 'delivery', row[0])
        except progress_buckets.Incomplete:
            pass
    return None


def refresh(conn, player, *, received=None):
    """Only an earlier ACK can supersede the first sheet. A missing row can always be rebuilt."""
    known = read(conn, player)
    if received is not None:
        # A fresh account gets its first pointer when progress is built.
        if known is None or (known and received >= known['delivery']):
            return
    elif known is not None:
        return
    current = reference(conn, player)
    if current != known:
        from .progress_index import UPSERT
        raw = progress_buckets.pack(player, 'account', 'delivery', current)
        conn.execute(UPSERT, (player, 'account', 'delivery', raw))


def locate(conn, player):
    known = read(conn, player)
    return reference(conn, player) if known is None else known


def date_args(conn, player):
    first = locate(conn, player)
    return (player, first['delivery'], first['targets'][0]) if first else (player, 0, 0)


def sheet(conn, player):
    first = locate(conn, player)
    if not first:
        return []
    targets = first['targets']
    marks = ','.join('?' for _ in targets)
    return conn.execute('SELECT DISTINCT t.id,t.status,t.spec,e.at' + _CONFIRMED +
                        f'AND d.delivery=? AND e.target IN ({marks})', (player, first['delivery'], *targets))
