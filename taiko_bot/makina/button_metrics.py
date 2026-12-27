"""Content-free counters, one line per production request. Never record names, text or indices."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
from time import monotonic

_active = ContextVar('makina_button_facts', default=None)


def mark(**values):
    current = _active.get()
    if current is not None:
        current.update(values)


@contextmanager
def measure(channel, reference):
    if os.getenv('TAIKO_MESSAGE_MODE') != 'live':
        yield
        return
    fields = dict(channel=channel, received=int(bool(reference)), malformed=int(reference == ''))
    token = _active.set(fields)
    started = monotonic()
    try:
        yield
    finally:
        _active.reset(token)
        fields['ms'] = int(1000 * (monotonic() - started))
        print('makina-buttons', *(f'{k}={v}' for k, v in fields.items()), flush=True)
