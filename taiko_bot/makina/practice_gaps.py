"""Independent goal anchors for a missing stretch of one physical score history."""
import json

from .ledger import encode


_WHERE = ' WHERE player=? AND chart=? AND end_publication=?'


def _anchors(row):
    # Keep the primary observation in the original format. A second active
    # binding is rare, but it has its own authorized lower bound and clock.
    first = json.loads(row['observation'])
    others = first.pop('otherAnchors', ())
    return [(row['started_at'], first), *others]


def _save(conn, key, anchors):
    if not anchors:
        conn.execute('DELETE FROM practice_evidence_gap' + _WHERE, key)
        return
    (start, first), *others = anchors
    if others:
        first = dict(first, otherAnchors=others)
    conn.execute('UPDATE practice_evidence_gap SET started_at=?,observation=?' + _WHERE,
                 (start, encode(first), *key))


def hold(conn, grant, chart, start, previous):
    """Under the ledger writer lock, remember each issuer just once."""
    key = (grant.player_id, chart, grant.publication_id)
    row = conn.execute('SELECT * FROM practice_evidence_gap' + _WHERE, key).fetchone()
    if row is None:
        conn.execute('INSERT INTO practice_evidence_gap VALUES(?,?,?,?,?,?)',
                     (*key, grant.sequence, start, encode(previous)))
        return
    anchors = _anchors(row)
    if not any(item.get('binding') == previous['binding'] for _, item in anchors):
        _save(conn, key, [*anchors, (start, previous)])


def pending(conn, grant, charts=None):
    """Return only this grant's original observations, never the other issuers' data."""
    for row in conn.execute('SELECT * FROM practice_evidence_gap WHERE player=? ORDER BY end_sequence',
                            (grant.player_id,)):
        if charts is not None and row['chart'] not in charts:
            continue
        for start, item in _anchors(row):
            if item.get('binding') == grant.binding_observation:
                yield dict(chart=row['chart'], end_sequence=row['end_sequence'],
                           end_publication=row['end_publication'], started_at=start), item


def resolved(conn, grant, gap):
    key = (grant.player_id, gap['chart'], gap['end_publication'])
    row = conn.execute('SELECT * FROM practice_evidence_gap' + _WHERE, key).fetchone()
    _save(conn, key, [(start, item) for start, item in _anchors(row)
                      if item.get('binding') != grant.binding_observation])
