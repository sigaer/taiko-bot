"""Names and stars from the current authoritative shelf, never from frozen task text."""
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from taiko_bot.portfolio.inputs import catalog_reads, read, stamps
from taiko_bot.portfolio.cn_shelf import offered_stars
from .presentation import copy
from .presentation.models import ChartDisplay
from .presentation.safety import safe_name


_FILES = ('song_data.json', 'song_data_raw.json')


@lru_cache(maxsize=2)
def _read(root, expected, overseas=False):
    paths = [root / name for name in _FILES]
    with catalog_reads():
        if stamps(paths) != expected:
            raise ValueError('catalog changed while it was read')
        merged, raw = map(read, paths)
    stars = offered_stars(merged, raw)
    if overseas and any('overseas' in (row.get('arcade_availability') or {}) for row in merged):
        from taiko_bot.regional_progress import overseas_levels, valid_star
        stars = {f"song:{row['id']}:course:{course}": value for row in merged
                 if not any('双打' in str(row.get(k) or '') for k in ('song_name', 'song_name_jp'))
                 for levels in (overseas_levels(row) or {},) for course in range(1, 6)
                 if (value := valid_star(levels.get(str(course))))}
    result = {}
    for row in merged:
        name = safe_name(row.get('song_name'))
        for course, difficulty in copy.DIFFICULTIES.items():
            key = f"song:{row['id']}:course:{course}"
            if key in stars and name:
                result[key] = ChartDisplay(name, difficulty, stars[key])
    return MappingProxyType(result)


def load_catalog(root, revision=None, source=None):
    """With the revision of a live grant, its fences prove the release and a known one needs no read here."""
    root = Path(root)
    return _read(root, stamps([root / name for name in _FILES], revision), source == 'hiroba')
