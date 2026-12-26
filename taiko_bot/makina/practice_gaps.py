"""Independent goal anchors for a missing stretch of one physical score history."""
import json

from .ledger import encode
from . import evidence


_WHERE = ' WHERE player=? AND chart=? AND end_publication=?'


def rotate(prior, incoming, *, through=None):
    """A binding switch cannot erase a disputed goal's read checkpoint.

    Retain only displaced observations with known adverse evidence. Ordinary
    watches still resume from their own signed baseline or last confirmed
    fact. No grant may use another binding's checkpoint to claim a play.
    """
    if not evidence.same_source_chart(prior, incoming):
        return incoming
    held = prior.pop('disputedCursors', {})
    if prior.get('counterResetSequence') or prior.get('scoreConflict'):
        held[prior['binding']] = prior
    original = held.pop(incoming['binding'], None)
    if original and evidence._same_player(incoming, original):
        # The caller checked the binding and chose an authorized lower
        # bound. Only a checkpoint within this same lease may supersede it.
        if (through is not None and incoming['sequence'] <= original['sequence'] <= through
                and (incoming['sequence'] < original['sequence']
                     or incoming['publication'] == original['publication'])):
            incoming = original
        elif incoming['publication'] == original['publication']:
            incoming = constrain(incoming, (original, ()))
    return dict(incoming, disputedCursors=held) if held else incoming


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


def constrain(cursor, repair):
    """Carry a recovered reset up to a later checkpoint without replaying payment.

    The next gap, or the current read cursor, may have advanced while an
    earlier page was missing. Preserve both sets of negative observations.
    """
    if not repair:
        return cursor
    prior, series = repair
    through = cursor['sequence']
    if through < prior['sequence'] or not evidence._same_player(prior, cursor):
        return cursor
    if through > prior['sequence']:
        first = series[0][cursor['chart']]['sequence']
        for index in range(prior['sequence'] + 1 - first, through + 1 - first):
            item = series[index][cursor['chart']]
            if not evidence._child(prior, item) or not evidence._same_player(prior, item):
                return cursor
            prior = evidence.advance(prior, item)
    if prior['publication'] != cursor['publication']:
        return cursor
    merged = cursor.copy()
    floor = dict(cursor.get('counterFloor', {}))
    for key, value in prior.get('counterFloor', {}).items():
        floor[key] = max(value, floor.get(key, 0))
    if floor:
        merged['counterFloor'] = floor
    if prior.get('scoreConflict'):
        merged['scoreConflict'] = True
    if prior.get('counterResetSequence', 0) > cursor.get('counterResetSequence', 0):
        merged['counterResetSequence'] = prior['counterResetSequence']
    return merged
