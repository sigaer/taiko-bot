"""Maintain derived recommendation structures against the live public catalog.

The reviewed index stays immutable. Its verified rows seed a single replaceable
runtime cache; no player records, Publications or recommendation batches are read.
"""
import argparse
import fcntl
import json
import logging
import os
from pathlib import Path
import tempfile

from .catalog_structure import OFFICIAL, algorithm_revision, build, read_index
from .cn_shelf import offered_stars
from .inputs import read, revision

LOG = logging.getLogger(__name__)


def validation_errors(header, catalog_revision, algorithm):
    errors = []
    if header.get('catalogRevision') != catalog_revision:
        errors.append('catalog_revision_mismatch')
    if header.get('algorithm') != algorithm:
        errors.append('algorithm_revision_mismatch')
    if header.get('official', {}).get('complete') is not True:
        errors.append('official_catalog_incomplete')
    if header.get('official', {}).get('source') != OFFICIAL:
        errors.append('official_catalog_source_mismatch')
    return errors


def charts_for(merged, raw):
    metadata = {int(row['id']): row for row in merged}
    for cid, stars in offered_stars(merged, raw).items():
        _, song, _, course = cid.split(':')
        song, course = int(song), int(course)
        meta = metadata[song]
        counts = meta.get('max_combo') or []
        notes = counts[course - 1] if course <= len(counts) else None
        yield dict(id=cid, song=song, course=course, title=meta.get('song_name') or cid,
                   stars=stars, notes=int(notes) if str(notes).isdecimal() else None,
                   path=meta.get('tja_path') or '')


def compatible_rhythm(config, seed_header, seed, header, rows):
    if not config.get('rhythm'):
        return {}
    rhythm = read(config['rhythm'])
    if rhythm['catalogRevision'] != seed_header['catalogRevision']:
        raise ValueError('rhythm_seed_revision_mismatch')
    # Rhythm evidence can only follow unchanged chart bytes and semantics.
    if seed_header['algorithm'] != header['algorithm']:
        return {}
    return {cid: value for cid, value in rhythm['charts'].items()
            if cid in rows and cid in seed and value.get('sourceHash')
            and value['sourceHash'] == rows[cid].get('sourceHash')
            and all(seed[cid].get(k) == rows[cid].get(k)
                    for k in ('sourceHash', 'course', 'stars', 'notes'))}


def load_material(root, songs, config, *, refresh=True, tja_root=None, asset_root=None):
    """Validate or atomically refresh only derived public recommendation material."""
    root, songs = Path(root), Path(songs)
    expected = revision(songs)
    algorithm = algorithm_revision()
    seed_header, seed = read_index(config['structureIndex'])
    anchor_errors = validation_errors(seed_header, seed_header['catalogRevision'], seed_header['algorithm'])
    if anchor_errors:
        raise ValueError(','.join(anchor_errors))
    cache = root / 'catalog-material.jsonl.gz'
    # Calculation workers already serialize; this also covers deployment checks.
    with (root / 'catalog-material.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = Path(config['structureIndex'])
        header, rows = seed_header, seed
        if cache.exists():
            try:
                header, rows = read_index(cache)
                previous = cache
            except (OSError, ValueError, EOFError, KeyError):
                LOG.warning('Recommendation derived index invalid; rebuilding from verified seed')
        errors = validation_errors(header, expected, algorithm)
        if errors:
            if not refresh:
                raise ValueError(','.join(errors))
            LOG.warning('Refreshing recommendation material: %s', ','.join(errors))
            merged, raw = read(songs / 'song_data.json'), read(songs / 'song_data_raw.json')
            charts = list(charts_for(merged, raw))
            official = dict(seed_header['official'], currentLocalProjection=dict(
                catalogRevision=expected, previousCatalogRevision=header['catalogRevision']))
            if tja_root is None:
                from taiko_bot.offline.ese_audio_sync import ESE_SYNC_REPO_PATH
                tja_root = ESE_SYNC_REPO_PATH
            if asset_root is None:
                from taiko_bot.offline.catalog_downloads import resource_root
                asset_root = resource_root(songs.parent)
            # Build off to the side. Failed or racing refreshes never replace a
            # previously complete artifact, and readers cannot see partial gzip.
            with tempfile.TemporaryDirectory(prefix='.catalog-material-', dir=root) as temp:
                candidate = Path(temp) / 'structure.jsonl.gz'
                stats = build(charts, Path(tja_root), candidate, expected, official,
                              previous=previous, asset_root=Path(asset_root))
                header, rows = read_index(candidate)
                if validation_errors(header, expected, algorithm):
                    raise ValueError('refreshed_structure_validation_failed')
                if {cid: row['stars'] for cid, row in rows.items()} != offered_stars(merged, raw):
                    raise ValueError('refreshed_structure_shelf_mismatch')
                if revision(songs) != expected:
                    raise ValueError('catalog_advanced_during_refresh')
                # Validate companion evidence before making this cache visible.
                compatible_rhythm(config, seed_header, seed, header, rows)
                os.replace(candidate, cache)
            LOG.info('Recommendation material refreshed: %s', json.dumps(stats, sort_keys=True))
        rhythm = compatible_rhythm(config, seed_header, seed, header, rows)
        if revision(songs) != expected:
            raise ValueError('catalog_advanced_during_refresh')
        return header, rows, rhythm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path)
    parser.add_argument('--songs', type=Path)
    parser.add_argument('--service-pid', type=int)
    parser.add_argument('--prepare', action='store_true', help='refresh derived cache if necessary')
    args = parser.parse_args()
    if args.service_pid is not None:
        if args.service_pid <= 0:
            parser.error('a running Bot is required to resolve its recommendation configuration')
        values = dict(item.split(b'=', 1) for item in
                      Path(f'/proc/{args.service_pid}/environ').read_bytes().split(b'\0') if b'=' in item)
        state = values.get(b'TAIKO_R21_STATE')
        if not state:
            print('Unified recommendation is not enabled; no material preflight required')
            return
        args.state = Path(os.fsdecode(state))
        args.songs = Path(os.fsdecode(values.get(b'TAIKO_CENTER_ROOT', b'/home/sigaer/taiko'))) / 'songs'
    if args.state is None or args.songs is None:
        parser.error('--state and --songs, or --service-pid, are required')
    logging.basicConfig(level=logging.INFO)
    header, rows, rhythm = load_material(args.state, args.songs,
        read(args.state / 'inputs' / 'catalog.json'), refresh=args.prepare)
    print(json.dumps(dict(catalogRevision=header['catalogRevision'], algorithm=header['algorithm'],
                         charts=len(rows), rhythmCharts=len(rhythm), validation='passed')))


if __name__ == '__main__':
    main()
