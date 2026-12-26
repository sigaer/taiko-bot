"""The R2 product pages. One small hook set per feature, called from the single engine transaction.

A feature module may define (all optional):
  PAGES     {command page name: screen slug}
  parse(tail) -> Command | None
  settle(conn, grant, now, state)          derived writes, after rewards, in the settlement transaction
  act(conn, grant, command, now, *, receipt=None) -> str    a player action with optional receipt data
  attach(conn, grant, state, command, now) -> object     read-only page facts, one snapshot
  hints(conn, grant, state, now) -> iterable[Hint]       short next things for the home page
  project(data, state, catalog) -> frozen display DTO    the only value the renderer receives
  render(screen) -> RenderedReply          screen.feature is that DTO
  LAYOUTS   {slug: draw(canvas, screen) -> height}
  subject(command, state) -> str           a stable, non-personal id for the visit receipt
"""
from dataclasses import dataclass
from importlib import import_module

NAMES = ('menu', 'relationship', 'keepsakes', 'correspondence', 'wardrobe', 'chapters')


@dataclass(frozen=True, slots=True)
class Hint:
    priority: int
    text: str
    label: str
    command: str


def modules():
    return tuple(import_module('.' + name, __package__) for name in NAMES)


def _pages():
    return {page: module for module in modules() for page in getattr(module, 'PAGES', {})}


def owner(page_name):
    return _pages().get(page_name)


def slugs():
    return {page: slug for module in modules() for page, slug in getattr(module, 'PAGES', {}).items()}


def layouts():
    return {slug: draw for module in modules() for slug, draw in getattr(module, 'LAYOUTS', {}).items()}


def parse(tail):
    for module in modules():
        reader = getattr(module, 'parse', None)
        command = reader(tail) if reader else None
        if command:
            return command
    return None


def settle(conn, grant, now, state):
    for module in modules():
        hook = getattr(module, 'settle', None)
        if hook:
            hook(conn, grant, now, state)


def hints(conn, grant, state, now):
    found = [hint for module in modules() if hasattr(module, 'hints') for hint in module.hints(conn, grant, state, now)]
    return tuple(sorted(found, key=lambda hint: -hint.priority)[:2])
