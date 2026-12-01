"""One Center binding observation; no score or materialization capabilities."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json

from .bot_binding_authority import BotBindingDenied, normalize_bot_principal
from .bot_binding_mutation import _entry, _read
from ...request_timing import phase


def read_selection(connection_factory, principal):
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
    body = {"rows": [asdict(row) for row in rows], "virtual": virtual}
    observation = sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return rows, virtual, observation


@dataclass(frozen=True)
class NativeBinding:
    player_id: str
    source: str
    observation: str


def native_binding(connection_factory, actor):
    from taiko_bot.makina.native import NativeReadError

    try:
        actor = normalize_bot_principal(actor)
    except BotBindingDenied as error:
        raise NativeReadError("unavailable") from error
    try:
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
    return NativeBinding(selected.identity, selected.source, observation)
