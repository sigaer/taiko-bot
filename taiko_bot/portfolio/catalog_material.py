"""Read the last complete recommendation index without catalog freshness gates.

Maintenance owns replacement. Queries neither rebuild the index nor wait on its
writer lock. The immutable reviewed index remains the bootstrap/recovery input.
"""
import argparse
import gzip
import json
import logging
import os
from pathlib import Path
import subprocess
import zlib

from .catalog_projection import charts_for
from .catalog_structure import OFFICIAL, read_index
from .inputs import read
from .public_materials import load, read_json

LOG = logging.getLogger(__name__)
INDEX_ERRORS = (OSError, ValueError, EOFError, KeyError, TypeError, zlib.error)


def authority_errors(header):
    errors = []
    if header.get('official', {}).get('complete') is not True:
        errors.append('official_catalog_incomplete')
    if header.get('official', {}).get('source') != OFFICIAL:
        errors.append('official_catalog_source_mismatch')
    return errors


def read_complete(path):
    return load('structure', (path,), lambda: _read_complete(path))


def _read_complete(path):
    return _validated(*read_index(path))


def _validated(header, rows):
    errors = authority_errors(header)
    if errors:
        raise ValueError(','.join(errors))
    return header, rows


def compatible_rhythm(config, seed_header, seed, header, rows):
    if not config.get('rhythm'):
        return {}
    try:
        rhythm = read_json(config['rhythm'])
        if (rhythm['catalogRevision'] != seed_header['catalogRevision']
                or seed_header['algorithm'] != header['algorithm']):
            return {}
        return {cid: value for cid, value in rhythm['charts'].items()
                if cid in rows and cid in seed and value.get('sourceHash')
                and value['sourceHash'] == rows[cid].get('sourceHash')
                and all(seed[cid].get(k) == rows[cid].get(k)
                        for k in ('sourceHash', 'course', 'stars', 'notes'))}
    except INDEX_ERRORS as error:
        LOG.warning('Optional recommendation rhythm unavailable: %s', type(error).__name__)
        return {}


def load_material(root, songs, config):
    """Use a complete cached index regardless of today's catalog/algorithm hash."""
    seed_header = seed = None
    try:
        header, rows = read_complete(Path(root) / 'catalog-material.jsonl.gz')
    except INDEX_ERRORS:
        header, rows = seed_header, seed = read_complete(config['structureIndex'])
    if config.get('rhythm') and seed is None:
        try:
            # The seed is optional here. Its header can reject incompatible
            # rhythm evidence, but only the fully validated index can admit it.
            from da2.runtime import run_id
            if not run_id():
                with gzip.open(config['structureIndex'], 'rb') as stream:
                    if json.loads(stream.readline())['algorithm'] != header['algorithm']:
                        return header, rows, {}
                seed_header, seed = read_complete(config['structureIndex'])
            else:
                from da2.compute import rhythm_bindings
                path = config['structureIndex']
                seed_header, seed = load('rhythm-bindings', (path,),
                                         lambda: _validated(*rhythm_bindings(path)))
        except INDEX_ERRORS:
            return header, rows, {}
    rhythm = compatible_rhythm(config, seed_header, seed, header, rows) if config.get('rhythm') else {}
    return header, rows, rhythm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path)
    parser.add_argument('--songs', type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--service-pid', type=int)
    group.add_argument('--service', help='read configured state from a running systemd service')
    parser.add_argument('--prepare', action='store_true', help='maintain the index; preserve it on failure')
    args = parser.parse_args()
    if args.service:
        args.service_pid = int(subprocess.check_output(
            ['systemctl', 'show', args.service, '-p', 'MainPID', '--value'], text=True, timeout=5).strip())
    if args.service_pid is not None:
        if args.service_pid <= 0:
            parser.error('a running Bot is required to resolve its recommendation configuration')
        values = dict(item.split(b'=', 1) for item in
                      Path(f'/proc/{args.service_pid}/environ').read_bytes().split(b'\0') if b'=' in item)
        state = values.get(b'TAIKO_R21_STATE')
        if not state:
            print(json.dumps(dict(validation='disabled', maintenance=dict(status='disabled'))))
            return
        args.state = Path(os.fsdecode(state))
        args.songs = Path(os.fsdecode(values.get(b'TAIKO_CENTER_ROOT', b'/home/sigaer/taiko'))) / 'songs'
    if args.state is None or args.songs is None:
        parser.error('--state and --songs, or a running service, are required')
    logging.basicConfig(level=logging.INFO)
    config = read(args.state / 'inputs' / 'catalog.json')
    maintenance = None
    if args.prepare:
        from .catalog_maintenance import refresh_material
        maintenance = refresh_material(args.state, args.songs, config)
    header, rows, rhythm = load_material(args.state, args.songs, config)
    print(json.dumps(dict(catalogRevision=header['catalogRevision'], algorithm=header['algorithm'],
                         charts=len(rows), rhythmCharts=len(rhythm), validation='passed', maintenance=maintenance)))


if __name__ == '__main__':
    main()
