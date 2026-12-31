"""Presentation preferences scoped to one render, including nested renders."""
from contextlib import contextmanager
from contextvars import ContextVar

_locale = ContextVar("render_locale", default=None)


@contextmanager
def presentation_scope(locale: str):
    if locale not in ("zh", "ja"):
        raise ValueError("unsupported render language")
    token = _locale.set(locale)
    try:
        yield
    finally:
        _locale.reset(token)


def local(zh: str, ja: str) -> str:
    return ja if _locale.get() == "ja" else zh


def viewer_render() -> bool:
    return _locale.get() is not None
