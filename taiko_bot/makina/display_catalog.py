"""Names and stars from the current authoritative shelf, never from frozen task text."""
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from taiko_bot.portfolio.inputs import catalog_reads, read, stamps
from taiko_bot.portfolio.cn_shelf import offered_stars, reconciled_stars
from taiko_bot.regional_progress import overseas_levels, valid_star
from .presentation import copy
from .presentation.models import ChartDisplay
from .presentation.safety import safe_name


_FILES = ('song_data.json', 'song_data_raw.json')


@dataclass(frozen=True, slots=True)
class Catalog:
    charts: Mapping[str, ChartDisplay]
    eligible: frozenset[str]
    titles: Mapping[str, str]
    uncertain: frozenset[str]


def _double(row):
    return any('双打' in str(row.get(k) or '') for k in ('song_name', 'song_name_jp'))


def _overseas(merged):
    stars, uncertain = {}, set()
    verified = False
    song_ids = set()
    for row in merged:
        song_id = str(row['id'])
        if not song_id.isascii() or not song_id.isdecimal() or int(song_id) <= 0 or int(song_id) in song_ids:
            raise ValueError('ambiguous overseas song identity')
        song_ids.add(int(song_id))
        if _double(row):
            continue
        availability = row.get('arcade_availability') or {}
        proof = availability.get('overseas') if isinstance(availability, Mapping) else None
        levels = overseas_levels(row) if isinstance(proof, Mapping) else None
        prefix = f"song:{int(row['id'])}:course:"
        if levels is None or proof.get('status') not in ('available_candidate', 'removed_candidate', 'not_applicable'):
            uncertain.update(prefix + str(course) for course in copy.DIFFICULTIES)
            continue
        verified = True
        for course in copy.DIFFICULTIES:
            if value := valid_star(levels.get(str(course))):
                stars[prefix + str(course)] = value
    if not verified:
        raise ValueError('missing overseas catalog evidence')
    return stars, uncertain


def _national(merged, raw):
    stars = reconciled_stars(merged, raw)
    # A discrepancy between the reconciled record and a course still
    # listed by both shelves suspends a target without retiring it.
    offered = offered_stars(merged, raw)
    uncertain = offered.keys() - stars.keys()
    if uncertain:
        for row in merged:
            if _double(row):
                uncertain.difference_update(f"song:{int(row['id'])}:course:{c}" for c in copy.DIFFICULTIES)
    return stars, uncertain


@lru_cache(maxsize=2)
def _read(root, expected, overseas=False):
    paths = [root / name for name in _FILES]
    with catalog_reads():
        if stamps(paths) != expected:
            raise ValueError('catalog changed while it was read')
        merged, raw = map(read, paths)
    if not isinstance(merged, list) or any(
            not isinstance(row, Mapping) or not isinstance(row.get('arcade_availability') or {}, Mapping)
            for row in merged):
        raise ValueError('invalid regional song catalog')
    stars, uncertain = _overseas(merged) if overseas else _national(merged, raw)
    result = {}
    for row in merged:
        name = safe_name(row.get('song_name'))
        for course, difficulty in copy.DIFFICULTIES.items():
            key = f"song:{int(row['id'])}:course:{course}"
            if key in stars and name:
                result[key] = ChartDisplay(name, difficulty, stars[key])
    return Catalog(MappingProxyType(result), frozenset(stars),
                   MappingProxyType({key: result[key].name if key in result else key for key in stars}),
                   frozenset(uncertain))


def snapshot(root, revision=None, source=None):
    """With the revision of a live grant, its fences prove the release and a known one needs no read here."""
    root = Path(root)
    return _read(root, stamps([root / name for name in _FILES], revision), source == 'hiroba')


def load_catalog(root, revision=None, source=None):
    return snapshot(root, revision, source).charts
