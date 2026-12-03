"""Pin the shared catalog for the lifetime of a Bot command."""
from contextlib import contextmanager
from contextvars import ContextVar

from taiko_bot.catalog_store import CatalogChangedError, CatalogSnapshot, CatalogStore

_store = CatalogStore()
_pinned: ContextVar[CatalogSnapshot | None] = ContextVar('public_song_catalog', default=None)
_in_request: ContextVar[bool] = ContextVar('public_song_request', default=False)


def get_snapshot(*, profile=None):
    from . import config
    mode = profile or config.profile()
    base = config.root() / 'songs'
    key = (base/'song_data.json', base/'song_alias.json', mode)
    current = _pinned.get()
    if current is not None and current.key == key:
        return current
    snapshot = _store.get(*key)
    if _in_request.get():
        _pinned.set(snapshot)
    return snapshot


@contextmanager
def catalog_request():
    # Acquire lazily inside execute_song's existing query-error handling. Nested
    # prefix resolution shares the enclosing command's pin, including brief().
    if _in_request.get():
        yield
        return
    token = _pinned.set(None)
    request_token = _in_request.set(True)
    try:
        yield
    finally:
        _pinned.reset(token)
        _in_request.reset(request_token)
