"""Chart availability in the center's reconciled Wahlap catalog."""
from collections.abc import Mapping


def _index(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('incomplete CN song catalog')
    result = {}
    for row in rows:
        key = str(row.get('id', '')) if isinstance(row, Mapping) else ''
        if not key.isascii() or not key.isdecimal() or int(key) <= 0 or int(key) in result:
            raise ValueError('ambiguous CN song identity')
        result[int(key)] = row
    return result


def offered_stars(merged, raw):
    """Both catalogs must list the song on the CN shelf; only Wahlap owns the stars.

    The center also keeps OTHER (2) and DOWN (1) rows and uses 0 for missing courses.
    """
    metas = _index(merged)
    charts = {}
    for song, row in _index(raw).items():
        if str(row.get('shelf_status')) != '0' or str(metas.get(song, {}).get('shelf_status')) != '0':
            continue
        for level in range(1, 6):
            value = str(row.get(f'level_{level}', '')).strip()
            if value.isascii() and value.isdecimal() and 1 <= int(value) <= 10:
                charts[f'song:{song}:course:{level}'] = int(value)
    return charts
