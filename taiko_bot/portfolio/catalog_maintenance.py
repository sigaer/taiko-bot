"""Atomic index maintenance, separate from availability of recommendation requests."""
import fcntl
import logging
import os
from pathlib import Path
import tempfile

from .catalog_material import INDEX_ERRORS, read_complete
from .catalog_projection import charts_for
from .catalog_structure import build
from .inputs import read, revision

LOG = logging.getLogger(__name__)


def refresh_material(root, songs, config, *, tja_root=None, asset_root=None):
    """Best effort: a failed refresh never replaces the last complete index."""
    root, songs = Path(root), Path(songs)
    try:
        with (root / 'catalog-material.lock').open('a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            cache = root / 'catalog-material.jsonl.gz'
            previous = None
            anchor = None
            for path in (cache, Path(config['structureIndex'])):
                try:
                    anchor, _ = read_complete(path)
                    previous = path
                    break
                except INDEX_ERRORS:
                    continue
            if anchor is None:
                raise ValueError('no_complete_structure_source')
            expected = revision(songs)  # provenance and maintenance race detection only
            merged, raw = read(songs / 'song_data.json'), read(songs / 'song_data_raw.json')
            charts = list(charts_for(merged, raw))
            if tja_root is None:
                from taiko_bot.offline.ese_audio_sync import ESE_SYNC_REPO_PATH
                tja_root = ESE_SYNC_REPO_PATH
            if asset_root is None:
                from taiko_bot.offline.catalog_downloads import resource_root
                asset_root = resource_root(songs.parent)
            with tempfile.TemporaryDirectory(prefix='.catalog-material-', dir=root) as temp:
                candidate = Path(temp) / 'structure.jsonl.gz'
                stats = build(charts, Path(tja_root), candidate, expected, anchor['official'],
                              previous=previous, asset_root=Path(asset_root))
                _, rows = read_complete(candidate)
                if not stats['indexed']:
                    raise ValueError('no_usable_structure_rows')
                if {cid: row['stars'] for cid, row in rows.items()} != {c['id']: c['stars'] for c in charts}:
                    raise ValueError('incomplete_structure_projection')
                if revision(songs) != expected:
                    raise ValueError('catalog_advanced_during_maintenance')
                os.replace(candidate, cache)
            LOG.info('Recommendation material refreshed: %s', stats)
            return dict(status='updated', **stats)
    except INDEX_ERRORS + (ArithmeticError,) as error:
        LOG.warning('Recommendation index maintenance failed; keeping last complete index: %s', type(error).__name__)
        return dict(status='retained', reason=type(error).__name__)
