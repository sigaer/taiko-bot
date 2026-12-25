"""Post-transport receipts. No inference from log lines, probes, passive settlement or rendering."""
from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from . import features
from .collection_catalog import BY_NUMBER
from .evidence import source_time
from .ledger import encode
from .memory_projection import ENTRIES
from .presentation.collection import selected_memory


# Longer than an ordinary picture upload. A reservation this old has an unknown outcome and can be taken over.
LEASE = 20
KEEP_INTENT = 30 * 86400
# Said once, but nothing is lost or hurt when two processes both say it. Not worth a write before sending.
SMALL_TALK = ('festival/', 'season/', 'habit/', 'attempt/')


def celebrations(receipt):
    return tuple(key for key in receipt.events if not key.startswith(SMALL_TALK))


@dataclass(frozen=True, slots=True)
class Receipt:
    page: str
    subject: str = ''
    bond_level: int | None = None
    copy_id: str = ''
    events: tuple[str, ...] = ()
    reference: str = '{}'


@dataclass(frozen=True, slots=True)
class History:
    first: int | None
    last: int | None
    bond: int | None
    copies: tuple[tuple[str, int], ...]


def platform_key(event, actor, command):
    """OneBot and QQ delivery ids have different names and scopes. Never store the raw id or actor."""
    key = getattr(event, 'message_id', None) or getattr(event, 'id', None)
    if not key:
        return ''
    room = getattr(event, 'group_id', None) or getattr(event, 'group_openid', None)
    identity = [type(event).__name__, str(actor), str(room), str(key), command.strip().casefold()]
    return sha256(encode(identity).encode()).hexdigest()


def ready(conn):
    return getattr(conn, 'postgres', False) or bool(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='makina_visit_event' AND type='table'").fetchone())


def delivered(conn, player, request):
    return bool(conn.execute("SELECT 1 FROM makina_visit WHERE player=? AND request_key=?",
                             (player, request)).fetchone())


def history(conn, player, now):
    # Unidentified sends cannot prove a unique analytics visit, but a
    # confirmed one yesterday rules out a "last opened 28 days ago" claim.
    # Seek each kind separately so passive receipts never lengthen a scan.
    endpoints = ' UNION ALL '.join(
        f"SELECT * FROM (SELECT delivered_at,id,bond_level FROM makina_visit "
        f"WHERE player=? AND kind='{kind}' AND delivered_at<=? "
        f"ORDER BY delivered_at {order},id {order} LIMIT 1) endpoint"
        for kind in ('visit', 'unidentified') for order in ('ASC', 'DESC'))
    rows = [tuple(row) for row in conn.execute(endpoints, (player, now) * 4)]
    first, last = min(rows, default=None), max(rows, default=None)
    copies = conn.execute("SELECT copy_id,delivered_at FROM makina_visit WHERE player=? AND copy_id<>'' "
                          "AND delivered_at<=? ORDER BY delivered_at DESC,id DESC LIMIT 96", (player, now))
    # Compare with the first confirmed level. A higher-priority event or a
    # menu delivery must not swallow a still-unannounced level change.
    return History(first[0] if first else None, last[0] if last else None, first[2] if first else None,
                   tuple((key, stamp) for key, stamp in copies))


def seen(conn, player, keys):
    keys = tuple(set(keys))
    if not keys:
        return frozenset()
    marks = ','.join('?' for _ in keys)
    return frozenset(row[0] for row in conn.execute(
        f"SELECT event_key FROM makina_visit_event WHERE player=? AND event_key IN ({marks})", (player, *keys)))


def claim(ledger, player, events, attempt, now, *, known=frozenset(), force=False):
    """Reserve every event before the network send, in one short transaction.

    'told' means another reply has confirmed one since this one was prepared,
    and 'busy' that another process is sending one. KNOWN events were already
    confirmed when this reply was prepared.
    """
    with ledger.transaction(receipt=True) as conn:
        if conn is None:
            return 'claimed'
        done = seen(conn, player, events)
        if done - known:
            return 'told'
        free = tuple(key for key in dict.fromkeys(events) if key not in done)
        if not free:
            return 'claimed'
        marks = ','.join('?' for _ in free)
        if not force and conn.execute(
                f"SELECT 1 FROM makina_send_intent WHERE player=? AND event_key IN ({marks}) "
                "AND state='sending' AND claimed_at>? LIMIT 1", (player, *free, now - LEASE)).fetchone():
            return 'busy'
        conn.execute('DELETE FROM makina_send_intent WHERE player=? AND claimed_at<?', (player, now - KEEP_INTENT))
        conn.execute('INSERT INTO makina_send_intent(player,event_key,attempt,claimed_at,state) VALUES '
                     + ','.join("(?,?,?,?,'sending')" for _ in free) +
                     ' ON CONFLICT(player,event_key) DO UPDATE SET attempt=excluded.attempt,'
                     'claimed_at=excluded.claimed_at,state=excluded.state',
                     tuple(value for key in free for value in (player, key, attempt, now)))
    return 'claimed'


def release(ledger, player, attempt, *, sent=None):
    """The send failed (sent=False) or its outcome is unknown. Either way the event may be told again."""
    with ledger.transaction(receipt=True) as conn:
        if conn is None:
            return
        if sent is False:
            conn.execute('DELETE FROM makina_send_intent WHERE player=? AND attempt=?', (player, attempt))
        else:
            conn.execute("UPDATE makina_send_intent SET state='unknown' WHERE player=? AND attempt=?", (player, attempt))


def prepare(command, state, screen):
    subject = ''
    if command.page_name == '回忆详情':
        memory = selected_memory(screen)
        if memory:
            subject = next(key for key, value in ENTRIES.items() if value[0] == memory.number)
    elif state.get('collection_outcome') == 'equipped':
        subject = BY_NUMBER[command.number].id if command.number in BY_NUMBER else ''
    module = features.owner(command.page_name)
    if module and hasattr(module, 'subject'):
        subject = module.subject(command, state)
    trace = state.get('visit_trace', {})
    basis = dict(trace.get('basis', {}))
    if command.page_name in ('共同经历', '适用目标'):
        from .presentation.companion import page_rows
        review = command.page_name == '共同经历'
        rows = state['companion']['records' if review else 'choices']
        visible = page_rows(command.page_name, screen.page_index, rows)[0]
        if review:
            basis['events'] = tuple((*row.event_ids, *row.support_ids) for row in visible)
        else:
            basis['targets'] = tuple(goal.number for goal in visible)
    return Receipt(command.page_name, subject, screen.profile.bond_level,
                   trace.get('copy_id', ''), trace.get('events', ()), encode(basis))


def score_key(grant, now):
    # Byte-identical verified objects are a conservative, reproducible subset
    # of visits without new scores. A changed object is never proof of a play.
    if (grant.source not in ('wahlap', 'hiroba') or grant.lineage != (grant.source, grant.player_id, ())
            or grant.ambiguous_charts):
        return ''
    stamp = source_time((grant.current.get('_meta') or {}).get('synced_at'))
    if stamp is None or stamp.timestamp() > now:
        return ''
    return sha256(encode([grant.binding_observation, grant.score_object]).encode()).hexdigest()


def acknowledge(ledger, grant, receipt, request, now, *, attempt='', score=None):
    """ATTEMPT makes a repeated write of one unidentified delivery idempotent, and settles its intent."""
    grant.verify()
    return _insert(ledger, grant.player_id, receipt, request, now, grant.verify,
                   score_key(grant, now) if score is None else score, attempt=attempt)


def held_sheet(ledger, player, request, now, verify):
    """Only called after an owner query re-sends an existing, non-empty sheet."""
    if not request:
        return False
    verify()
    return _insert(ledger, player, Receipt('推荐歌曲'), request, now, verify, '', kind='held_sheet')


def _insert(ledger, player, receipt, request, now, verify, score, *, kind='visit', attempt=''):
    if request == '':
        kind = 'unidentified'
    request = request or attempt or uuid4().hex
    with ledger.transaction(receipt=True) as conn:
        if conn is None:
            return False
        if kind == 'held_sheet' and not conn.execute(
                'SELECT 1 FROM player WHERE player=?', (player,)).fetchone():
            return False
        inserted = conn.execute(
            'INSERT INTO makina_visit(player,request_key,delivered_at,kind,page,subject,score_key,'
            'copy_id,bond_level,reference) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(player,request_key) DO NOTHING',
            (player, request, now, kind, receipt.page, receipt.subject, score,
             receipt.copy_id, receipt.bond_level, receipt.reference))
        if receipt.events:
            # The same request can be answered by two processes. Whichever visit
            # row came first, what this confirmed reply told stays told.
            # An ordinary pass, a PB and a crown may all describe the same play.
            # A later repair may present any one of those aliases in isolation.
            conn.executemany('INSERT INTO makina_visit_event(player,event_key,request_key) VALUES(?,?,?) '
                             'ON CONFLICT(player,event_key) DO NOTHING',
                             ((player, key, request) for key in receipt.events))
            if attempt and celebrations(receipt):
                conn.execute('DELETE FROM makina_send_intent WHERE player=? AND attempt=?', (player, attempt))
        verify()
        return bool(inserted.rowcount)
