"""Stable, non-identifying inbound keys shared by normal and maintenance handlers."""
from hashlib import sha256
from uuid import UUID

from .ledger import encode


def _event_name(event):
    # In QQ an @ mention changes the SDK event variant, not the destination.
    kind = type(event).__name__
    if type(event).__module__.startswith('nonebot.adapters.qq'):
        return {'GroupMessageCreateEvent': 'GroupAtMessageCreateEvent',
                'MessageCreateEvent': 'AtMessageCreateEvent'}.get(kind, kind)
    return kind


def conversation_key(event, actor):
    """Scope an interactive command to one sender in one private, group or guild chat."""
    group = 'group_openid' if getattr(event, 'group_openid', None) is not None else 'group_id'
    rooms = [(field, str(value)) for field in (group, 'guild_id', 'channel_id')
             if (value := getattr(event, field, None)) is not None]
    return sha256(encode([type(event).__module__, _event_name(event), str(actor), rooms]).encode()).hexdigest()


def platform_key(event, actor, command):
    """OneBot and QQ delivery ids have different names and scopes. Never store the raw id or actor."""
    key = getattr(event, 'message_id', None)
    if key is None or not str(key).strip():
        key = getattr(event, 'id', None)
    if key is None or not str(key).strip():
        return ''
    # Preserve the existing key for private chats and ordinary groups.
    room = getattr(event, 'group_openid', None)
    if room is None:
        room = getattr(event, 'group_id', None)
    if any(getattr(event, k, None) is not None for k in ('guild_id', 'channel_id')):
        room = conversation_key(event, actor)
    identity = [_event_name(event), str(actor), str(room), str(key), command.strip().casefold()]
    return sha256(encode(identity).encode()).hexdigest()


# An unbound message cannot own a player foreign key. The existing run's
# transaction inbox can record refusal without resolving a player at all.
# Keep the scope inside the digest: growth.inbox is shared between runs.
_PRODUCER = 'makina.refused'
_LOCAL = 'CREATE TABLE makina_refused (operation_id TEXT PRIMARY KEY NOT NULL)'


def _operation(conn, request):
    scope = 'offline'
    if getattr(conn, 'postgres', False):
        from da2.runtime import run_id
        scope = run_id()
    token = sha256(encode([_PRODUCER, scope, request]).encode()).digest()
    return str(UUID(bytes=token[:16]))


def _local_inbox(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='makina_refused' AND type='table'").fetchone()


def refuse(ledger, request):
    """Only the first claimant may reply. No current player is needed."""
    if not request:
        return True
    with ledger.transaction() as conn:
        operation = _operation(conn, request)
        if getattr(conn, 'postgres', False):
            result = conn.execute('INSERT INTO inbox(producer,operation_id,aggregate_id,sequence,digest) '
                                  'VALUES(?,?,?,1,?) ON CONFLICT DO NOTHING',
                                  (_PRODUCER, operation, operation, sha256(b'refused').hexdigest()))
        else:
            if not _local_inbox(conn):
                conn.execute(_LOCAL)
            result = conn.execute('INSERT INTO makina_refused VALUES(?) ON CONFLICT DO NOTHING', (operation,))
        return bool(result.rowcount)


def refused(conn, request):
    operation = _operation(conn, request)
    if getattr(conn, 'postgres', False):
        return bool(conn.execute('SELECT 1 FROM inbox WHERE producer=? AND operation_id=?',
                                 (_PRODUCER, operation)).fetchone())
    return bool(_local_inbox(conn) and conn.execute(
        'SELECT 1 FROM makina_refused WHERE operation_id=?', (operation,)).fetchone())


def update_claim(ledger, request, now, *, committed=False):
    """Reserve one pull even for an account with no player FK yet.

    Only the inbox owns the network boundary. Its second marker means that
    the upstream writer returned successfully. Neither marker proves rewards.
    """
    producer = 'makina.updated' if committed else 'makina.update'
    with ledger.transaction() as conn:
        operation = _operation(conn, request)
        if getattr(conn, 'postgres', False):
            result = conn.execute('INSERT INTO inbox(producer,operation_id,aggregate_id,sequence,digest) '
                                  'VALUES(?,?,?,1,?) ON CONFLICT DO NOTHING',
                                  (producer, operation, operation, sha256(producer.encode()).hexdigest()))
        else:
            # SQLite's isolated simulations have no DA2 foundation schema.
            conn.execute('CREATE TABLE IF NOT EXISTS makina_update_inbox (producer TEXT, operation_id TEXT, '
                         'applied_at INTEGER, PRIMARY KEY(producer,operation_id))')
            result = conn.execute('INSERT INTO makina_update_inbox VALUES(?,?,?) ON CONFLICT DO NOTHING',
                                  (producer, operation, now))
        return bool(result.rowcount)


def interrupted(conn, request, now):
    """An in-flight duplicate must not answer the first worker's message."""
    operation = _operation(conn, request)
    if getattr(conn, 'postgres', False):
        rows = conn.execute('SELECT producer,EXTRACT(EPOCH FROM applied_at)::bigint FROM inbox '
                            'WHERE producer IN (?,?) AND operation_id=?',
                            ('makina.update', 'makina.updated', operation))
    else:
        rows = conn.execute('SELECT producer,applied_at FROM makina_update_inbox WHERE operation_id=?', (operation,))
    times = dict(rows)
    if 'makina.updated' in times:
        return 'settle' if now - times['makina.updated'] >= 60 else ''
    return 'unknown' if now - times['makina.update'] >= 900 else ''
