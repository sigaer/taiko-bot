"""Names and stars from the current authoritative shelf, never from frozen task text."""
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from taiko_bot.portfolio.inputs import read, stamp
from taiko_bot.portfolio.cn_shelf import offered_stars
from .presentation import copy
from .presentation.models import ChartDisplay
from .presentation.safety import safe_name


@lru_cache(maxsize=2)
def _read(root, stamps):
    merged, raw = (read(root / name) for name in ('song_data.json', 'song_data_raw.json'))
    stars = offered_stars(merged, raw)
    result = {}
    for row in merged:
        name = safe_name(row.get('song_name'))
        for course, difficulty in copy.DIFFICULTIES.items():
            key = f"song:{row['id']}:course:{course}"
            if key in stars and name:
                result[key] = ChartDisplay(name, difficulty, stars[key])
    return MappingProxyType(result)


def load_catalog(root):
    root = Path(root)
    return _read(root, tuple(stamp(root / name) for name in ('song_data.json', 'song_data_raw.json')))
