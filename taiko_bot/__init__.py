"""Catalog-only workers can resolve song IDs without loading the Bot config."""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .settings import get_settings

__all__ = ("get_settings",)


def __getattr__(name):
    if name == "get_settings":
        from .settings import get_settings

        return get_settings
    raise AttributeError(name)
