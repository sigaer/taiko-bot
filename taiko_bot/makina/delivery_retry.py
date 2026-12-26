"""A short, binding-specific retry queue for replies the transport already confirmed.

Only used when the visit transaction failed twice. A lost send, a timeout or
an unverified binding never enters this queue. Its data is exactly the pending
receipt, with no response body, nickname or platform account.
"""
from dataclasses import asdict
from hashlib import sha256
import json
import logging
import sqlite3

from .ledger import encode
from .request_identity import refused

LIMIT = 8
_LOG = logging.getLogger(__name__)


def transient(error):
    """Connectivity and contention can recover. Never retry a permission or constraint error."""
    return isinstance(error, (sqlite3.OperationalError, TimeoutError)) or any(
        kind.__module__.startswith('psycopg2') and kind.__name__ in ('OperationalError', 'InterfaceError')
        for kind in type(error).__mro__)


def _key(grant):
    return grant.player_id, 'visit.retry.' + grant.binding_observation


def _waiting(conn, grant):
    row = conn.execute("SELECT value FROM makina_setting WHERE player=? AND name=?", _key(grant)).fetchone()
    return json.loads(row[0]) if row else []


def has_preview(conn, grant, preview, opened, now):
    """A confirmed preview awaiting recovery on this exact binding."""
    return any(item['receipt']['page'] == '分享' and item['receipt']['subject'] == 'preview/' + preview
               and opened <= item['now'] <= now for item in _waiting(conn, grant))


RECEIPT = 'receipt/'


def receipt_key(request):
    return RECEIPT + sha256(request.encode()).hexdigest()


def status(conn, grant, request):
    """Single point lookup for the replay and duplicate-message checks."""
    if not request:
        return bool(_waiting(conn, grant)), False
    pending, delivered = conn.execute("""SELECT
        EXISTS(SELECT 1 FROM makina_setting WHERE player=? AND name=?),
        EXISTS(SELECT 1 FROM makina_visit WHERE player=? AND request_key=?)""",
        (*_key(grant), grant.player_id, request)).fetchone()
    return bool(pending), bool(delivered) or refused(conn, request)


def defer(ledger, grant, receipt, request, now, attempt, score):
    grant.verify()
    with ledger.transaction(receipt=True) as conn:
        if conn is None:
            return False
        pending = _waiting(conn, grant)
        if any(item['attempt'] == attempt for item in pending):
            return True
        if len(pending) >= LIMIT:
            return False
        if request and receipt.reserved:
            # A known transport ACK does not expire with an in-flight send.
            # Keep the request hash searchable across accounts until the
            # original grant commits the receipt and releases this attempt.
            conn.execute("INSERT INTO makina_send_intent(player,event_key,attempt,claimed_at,state) "
                         "VALUES(?,?,?,?,'sending') ON CONFLICT(player,event_key) DO NOTHING",
                         (grant.player_id, receipt_key(request), attempt, now))
        pending.append(dict(receipt=asdict(receipt), request=request, now=now, attempt=attempt, score=score))
        conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                     'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                     (*_key(grant), encode(pending), now))
        grant.verify()
    _LOG.warning('Makina confirmed receipt queued for recovery')
    return True


def recover(conn, grant):
    """The receipt, event keys, intent release and queue deletion commit together."""
    from . import visits
    grant.verify()
    for item in _waiting(conn, grant):
        receipt = item.pop('receipt')
        receipt['events'] = tuple(receipt['events'])
        visits.write(conn, grant.player_id, visits.Receipt(**receipt), **item)
    conn.execute('DELETE FROM makina_setting WHERE player=? AND name=?', _key(grant))
    grant.verify()
