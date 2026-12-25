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
def _read(root, expected):
    paths = [root / name for name in _FILES]
    with catalog_reads():
        if stamps(paths) != expected:
            raise ValueError('catalog changed while it was read')
        merged, raw = map(read, paths)
    stars = offered_stars(merged, raw)
    result = {}
    for row in merged:
        name = safe_name(row.get('song_name'))
        for course, difficulty in copy.DIFFICULTIES.items():
            key = f"song:{row['id']}:course:{course}"
            if key in stars and name:
                result[key] = ChartDisplay(name, difficulty, stars[key])
    return MappingProxyType(result)


def load_catalog(root, revision=None):
    """With the revision of a live grant, its fences prove the release and a known one needs no read here."""
    root = Path(root)
    return _read(root, stamps([root / name for name in _FILES], revision))
