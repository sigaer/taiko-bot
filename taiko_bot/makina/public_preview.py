"""Exact, human-readable preview names. No prices, ownership or list positions in commands."""
from collections import Counter

from . import wardrobe_catalog as shelf
from .collection_catalog import TITLES
from .qq import Command


def names(products):
    # Use the entire published catalogue so sorting, inventory and dates cannot retarget a card.
    def category(item):
        return shelf.KINDS[getattr(item, 'kind', 'title')]

    products = tuple(products)
    bare = Counter(item.name for item in products)
    pairs = Counter((category(item), item.name) for item in products)
    result = {}
    for item in products:
        name = item.name
        if bare[name] > 1:
            name = category(item) + ' ' + name
            if pairs[category(item), item.name] > 1:
                theme = getattr(item, 'theme', 0)
                name = (shelf.THEME[theme].name if theme else '常驻') + ' ' + name
        if name in result:
            raise ValueError('Ambiguous public preview name')
        result[name] = item
    return result


PUBLIC = names([*shelf.BY_NUMBER.values(), *(title for title in TITLES if title.price)])
BY_NUMBER = {item.number: name for name, item in PUBLIC.items()}


def command(number):
    item = PUBLIC[BY_NUMBER[number]]
    verb = '试戴' if getattr(item, 'kind', 'title') == 'title' else '试穿'
    return 'makina ' + verb + ' ' + BY_NUMBER[number]


def button(label, number):
    name = BY_NUMBER[number]
    text = command(number)
    return (label if name == PUBLIC[name].name else name), text, False


def parse(tail):
    verb, _, name = tail.partition(' ')
    if verb not in ('试穿', '试戴'):
        return None
    product = PUBLIC.get(name)
    if product is None or verb == '试戴' and getattr(product, 'kind', 'title') != 'title':
        return None
    if product.number < shelf.FIRST_NUMBER:
        verb = '试戴'
    return Command(verb, number=product.number, public_preview=True,
                   preference=str(product.number) if verb == '试穿' else None)
