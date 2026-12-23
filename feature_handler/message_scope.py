"""Read the group switches once for one message.

NoneBot asks every command's rule about the same message. The switches live in
the database and take effect with the next message, so nothing is kept between
two messages: only the rules of one message share what the first of them read.
"""
import time
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar

_LIMIT = 32     # messages dispatched at the same time
_SECONDS = 5.0  # a slow command may still be running when later rules are asked
_recent = OrderedDict()
_scope = ContextVar("feature_message_scope", default=None)


@contextmanager
def message(event):
    known = _recent.get(id(event))
    # Holding the event keeps its id from being reused by another message.
    if known is None or known[0] is not event or time.monotonic() - known[1] > _SECONDS:
        known = _recent[id(event)] = event, time.monotonic(), {}
        _recent.move_to_end(id(event))
        while len(_recent) > _LIMIT:
            _recent.popitem(last=False)
    token = _scope.set(known[2])
    try:
        yield
    finally:
        _scope.reset(token)


def once(key, read):
    values = _scope.get()
    if values is None:
        return read()
    if key not in values:
        values[key] = read()
    return values[key]


def forget():
    """A switch was changed here: later rules of the same message see it too."""
    for _, _, values in _recent.values():
        values.clear()
