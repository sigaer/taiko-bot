"""Fingerprint the installed modules used for matching and identity verification."""
from pathlib import Path

from fuzzywuzzy import fuzz, utils
from sakura_taiko_core.chart import identity, matching
from sakura_taiko_core.parser import chart_analysis, tja_mapping
from taiko_application.query import context, song, song_index, song_matching, song_phonetics
from taiko_bot import catalog_store

from .envelope import json_bytes
from .files import digest


def code_fingerprint():
    files = {m.__name__: Path(m.__file__) for m in (
        catalog_store, context, song, song_index, song_matching, song_phonetics,
        identity, matching, chart_analysis, tja_mapping, fuzz, utils)}
    for name in ('blocks', 'envelope', 'files', 'provider_code', 'resolve', 'service', 'tja_index'):
        files['taiko_bot.readonly.' + name] = Path(__file__).with_name(name + '.py')
    return digest(json_bytes({name: digest(path.read_bytes()) for name, path in files.items()}))
