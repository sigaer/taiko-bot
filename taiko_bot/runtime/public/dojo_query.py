"""Resolve structured dan song references from the existing progress catalogs."""
from __future__ import annotations

from .catalog import dataset
import re
import unicodedata
from pathlib import Path

from taiko_application.dani.common import _NUMERIC_DAN_ALIASES, _NUMERIC_KYU_ALIASES


_REFERENCE = re.compile(
    r"(?:虹)?(?:20)?(?P<year>2[0-6])"
    r"(?P<grade>[一二三四五]級|初段|[二三四五六七八九十]段|[1-9]段|10段|[1-5]級|玄人|名人|超人|達人)"
    r"(?P<order>[123一二三])"
)
_TRADITIONAL = str.maketrans({'级': '級', '达': '達'})


def parse_dojo_song_reference(text: str) -> tuple[str, str, int] | None:
    value = ''.join(unicodedata.normalize('NFKC', text or '').split()).translate(_TRADITIONAL)
    match = _REFERENCE.fullmatch(value)
    if match is None:
        return None
    grade = match['grade']
    if grade[:-1].isdigit():
        number = int(grade[:-1])
        grade = (_NUMERIC_DAN_ALIASES if grade.endswith('段') else _NUMERIC_KYU_ALIASES)[number]
    order = {'一': 1, '二': 2, '三': 3}.get(match['order']) or int(match['order'])
    return '20' + match['year'], grade, order


def query_dojo_song(reference: tuple[str, str, int], songs_dir: Path, song_index, legacy=None):
    year, grade_name, order = reference
    filename = (f'grade_dojo_nijiiro_{year}_simple.json' if year in {'2025', '2026'}
                else 'grade_dojo_nijiiro_history_simple.json')
    # These are the same public datasets used by progress, including client caches.
    # Read only on a structured query so data corrections are immediately visible.
    try:
        payload = dataset(songs_dir / filename)
    except FileNotFoundError:
        return [], None
    if year not in {'2025', '2026'}:
        payload = payload.get('versions', {}).get(year, {})
    for grade in payload.get('grades', []):
        if grade.get('grade', '').translate(_TRADITIONAL) != grade_name:
            continue
        songs = grade.get('songs', [])
        if order > len(songs):
            break
        song = songs[order - 1]
        try:
            sid = int(song.get('id'))
        except (TypeError, ValueError):
            break
        # The client index already excludes hidden songs. Never resolve missing
        # or unavailable entries through fuzzy title/alias matching.
        if legacy and sid not in song_index.id_to_title:
            sid = legacy.get(sid, sid)
        if sid > 0 and not song.get('unavailable') and sid in song_index.id_to_title:
            return [[sid, song_index.id_to_title[sid]]], 'exact_id'
        break
    return [], None
