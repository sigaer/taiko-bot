"""Versioned, packaged catalogs. Public title numbers are stable across pages."""
from dataclasses import dataclass
from .goal_catalog import FAMILIES as GOAL_FAMILIES, TITLE_ROWS as GOAL_TITLES
from .rule_config import read
from .legacy_catalog import TITLE_ROWS


def catalog(name):
    return read(name + '.v1.json')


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


# The installed JSON snapshot is immutable. Only what a player reads is worded here.
FAMILY_NAMES = {'makina_level': '成长等级'}
RULE_WORDS = {
    'high_growth_week': '本周成长到达第四阶段的周数',
    'companion': '成长等级达到十级且羁绊等级达到五级',
}
TITLE_WORDS = {'lasting_partner': '一起走到成长 10 级、羁绊 5 级的纪念。'}


def stages(families):
    for family, theme, label, rule, unit, levels in families:
        label = FAMILY_NAMES.get(family, label)
        rule = RULE_WORDS.get(family, rule)
        for index, (threshold, name, *item) in enumerate(levels, 1):
            yield Achievement(f'{family}_{threshold}', family, theme, label, rule, unit,
                              index, threshold, name, item[0] if item else None)


_items = catalog('collection')
_rules = catalog('achievements')
CATALOG_VERSION = _items['version']
ACHIEVEMENT_VERSION = _rules['version']
TITLES = tuple(Title(number, key, name, TITLE_WORDS.get(key, description), price)
               for number, key, name, description, price in (*_items['titles'], *TITLE_ROWS, *GOAL_TITLES))
BY_NUMBER = {title.number: title for title in TITLES}
BY_ID = {title.id: title for title in TITLES}
ACHIEVEMENTS = tuple(stages((*_rules['families'], *GOAL_FAMILIES)))
