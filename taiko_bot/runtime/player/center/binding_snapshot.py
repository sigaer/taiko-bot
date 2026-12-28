"""One Center binding observation; no score or materialization capabilities."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os

from .bot_binding_authority import BotBindingDenied, normalize_bot_principal
from .bot_binding_mutation import _entry, _read
from ...request_timing import phase


def _legacy_selection(connection_factory, principal):
    connection = connection_factory()
    cursor = None
    try:
        cursor = connection.cursor()
        with phase("db.read"):
            rows, virtual = _read(cursor, principal, locked=False)
            connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()
    return rows, virtual


def read_selection(connection_factory, principal):
    if "TAIKO_DA2_RUN_ID" in os.environ:
        from da2.runtime_score_binding import selection
        rows, virtual = selection(principal)
    else:
        rows, virtual = _legacy_selection(connection_factory, principal)
    return rows, virtual, _observation(rows, virtual)


def _observation(rows, virtual):
    body = {"rows": [asdict(row) for row in rows], "virtual": virtual}
    observation = sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return observation


def _native_selection(actor):
    # The original observation also identifies evidence and settlement. Keep it
    # stable. Separately fence buttons across A -> B -> A, including a virtual
    # selection and an intervening visibility revocation with identical values.
    if 'TAIKO_DA2_RUN_ID' not in os.environ:
        raise RuntimeError('requires native principal storage')
    from da2.runtime import session
    with session('principal', readonly=True) as cursor:
        rows, virtual = _read(cursor, actor, locked=False)
        cursor.execute('SELECT row_id,xmin::text FROM bind WHERE qq=%s ORDER BY row_id LIMIT 129', (actor,))
        versions = cursor.fetchall()
        cursor.execute('SELECT updated_at::text,xmin::text FROM taiko_bind_identity_state WHERE identity_key=%s',
                       (actor,))
        version = sha256(json.dumps([versions, cursor.fetchone()]).encode()).hexdigest()
    return rows, virtual, _observation(rows, virtual), version


@dataclass(frozen=True)
class NativeBinding:
    player_id: str
    source: str
    observation: str
    revision: str = ''
    current: bool = True


def native_binding(connection_factory, actor):
    from taiko_bot.makina.native import NativeReadError

    try:
        actor = normalize_bot_principal(actor)
    except BotBindingDenied as error:
        raise NativeReadError("unavailable") from error
    try:
        revision = ''
        if 'TAIKO_DA2_RUN_ID' in os.environ:
            rows, virtual, observation, revision = _native_selection(actor)
        else:
            rows, virtual, observation = read_selection(connection_factory, actor)
    except AssertionError:
        raise
    except Exception as error:
        # Keep driver diagnostics, malformed rows and host configuration out
        # of QQ. There is no local/cache fallback for a failed Center proof.
        raise NativeReadError("unavailable") from error
    if not rows:
        raise NativeReadError("unbound")
    if virtual:
        raise NativeReadError("merged")
    selected = rows[_entry(rows, virtual)["current_index"]]
    return NativeBinding(selected.identity, selected.source, observation, revision, bool(selected.current))
