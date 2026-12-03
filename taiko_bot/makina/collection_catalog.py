"""Versioned, packaged catalogs. Public title numbers are stable across pages."""
from dataclasses import dataclass
from importlib.resources import files
import json
from .legacy_catalog import TITLE_ROWS


def catalog(name):
    return json.loads(files(__package__).joinpath(name + '.v1.json').read_text(encoding='utf-8'))


@dataclass(frozen=True)
class Title:
    number: int
    id: str
    name: str
    description: str
    price: int | None


@dataclass(frozen=True)
class Achievement:
    id: str
    family: str
    theme: str
    family_name: str
    rule: str
    unit: str
    stage: int
    threshold: int
    name: str
    item_id: str | None


def stages(families):
    for family, theme, label, rule, unit, levels in families:
        for index, (threshold, name, *item) in enumerate(levels, 1):
            yield Achievement(f'{family}_{threshold}', family, theme, label, rule, unit,
                              index, threshold, name, item[0] if item else None)


_items = catalog('collection')
_rules = catalog('achievements')
CATALOG_VERSION = _items['version']
ACHIEVEMENT_VERSION = _rules['version']
TITLES = tuple(Title(*row) for row in (*_items['titles'], *TITLE_ROWS))
BY_NUMBER = {title.number: title for title in TITLES}
BY_ID = {title.id: title for title in TITLES}
ACHIEVEMENTS = tuple(stages(_rules['families']))
