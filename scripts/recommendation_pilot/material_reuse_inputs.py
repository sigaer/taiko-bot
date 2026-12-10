"""Seal benchmark dependencies in anonymous RAM files, without copying scores.

Scratch contains directories and /proc links only. Descriptors close on normal
exit or process death; source catalogs, player files and assets stay untouched.
"""
from contextlib import contextmanager, ExitStack
import fcntl
import json
import os
from pathlib import Path

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.bot import PUBLIC_FILES
from taiko_bot.portfolio.calculation_worker import public_revision
from taiko_bot.portfolio.public_materials import file_stamp


@contextmanager
def pinned_inputs(root, songs, requests, scratch):
    root, songs = Path(root), Path(songs)
    revision = public_revision(root, songs)
    target = Path(scratch) / 'pinned-inputs'
    state, catalog = target/'state', target/'songs'
    (state/'inputs').mkdir(parents=True, mode=0o700)
    catalog.mkdir(mode=0o700)
    sources = {}
    with ExitStack() as stack:
        def seal(destination, raw):
            fd = os.memfd_create('taiko-benchmark-input', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
            stack.callback(os.close, fd)
            data = memoryview(raw)
            while data:
                data = data[os.write(fd, data):]
            os.fchmod(fd, 0o400)
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS,
                        fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
            destination.symlink_to(f'/proc/{os.getpid()}/fd/{fd}')

        def copy(source, destination, *, optional=False):
            source = Path(source)
            try:
                before = file_stamp(source)
                raw = source.read_bytes()
            except FileNotFoundError:
                if optional:
                    return
                raise
            if file_stamp(source) != before:
                raise ValueError('benchmark input changed while pinning')
            sources[source] = before
            seal(destination, raw)

        for name in (*PUBLIC_FILES, 'song_score.json', 'taiko_goku_all_levels_stream.json'):
            copy(songs/name, catalog/name, optional=name not in PUBLIC_FILES)
        copy(root/'catalog-material.jsonl.gz', state/'catalog-material.jsonl.gz', optional=True)
        config_path = root/'inputs/catalog.json'
        config_stamp = file_stamp(config_path)
        config = json.loads(config_path.read_bytes())
        sources[config_path] = config_stamp
        for name in ('structureIndex', 'rhythm'):
            if config.get(name):
                destination = state/('public-' + name + ('.gz' if name == 'structureIndex' else '.json'))
                copy(config[name], destination)
                config[name] = str(destination)
        seal(state/'inputs/catalog.json', json.dumps(config).encode())
        staged = []
        for index, request in enumerate(requests):
            descriptor_name = 'player-' + digest(request['player']) + '.json'
            source = root/'inputs'/descriptor_name
            if source.exists():
                stamp = file_stamp(source)
                descriptor = json.loads(source.read_bytes())
                sources[source] = stamp
                for name in ('cohort', 'acceptedPortfolio', 'scoreSeed'):
                    if descriptor.get(name):
                        destination = state/f'private-{index}-{name}.json'
                        copy(descriptor[name], destination)
                        descriptor[name] = str(destination)
                seal(state/'inputs'/descriptor_name, json.dumps(descriptor).encode())
            staged.append(dict(request, root=str(state), songs=str(catalog)))
        if public_revision(root, songs) != revision or any(file_stamp(p) != stamp for p, stamp in sources.items()):
            raise ValueError('benchmark input set changed while pinning')
        yield staged
