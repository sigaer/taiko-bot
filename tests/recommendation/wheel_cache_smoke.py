"""Run the four catalog cache paths in a wheel installed without dependencies.

Read the installed loaders, including the shared center cache and its two real
re-exports. Observe JSON rows at the input to Core. The full Core grouping and
switch-back assertions run separately in catalog_revision.py.
"""
import ast
from functools import lru_cache
import hashlib
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


distribution = importlib.metadata.distribution('taiko-bot')
assert not json.loads(distribution.read_text('direct_url.json') or '{}').get('dir_info', {}).get('editable')
CENTER = 'taiko_bot.runtime.player.center'
CLIENT = 'taiko_bot.runtime.player.client.recommendation_support.catalog'


def installed(name):
    relative = name.replace('.', '/') + '.py'
    assert relative in {str(p) for p in distribution.files}, relative
    return Path(distribution.locate_file(relative)).resolve(strict=True)


def functions(name, names, **bindings):
    """Execute installed function bodies and decorators without loading a Bot driver."""
    path = installed(name)
    body = [n for n in ast.parse(path.read_text()).body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {f.name for f in body} == set(names), name
    future = ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)
    module = ModuleType(name)
    module.__dict__.update(json=json, Path=Path, lru_cache=lru_cache, **bindings)
    tree = ast.fix_missing_locations(ast.Module(body=[future, *body], type_ignores=[]))
    exec(compile(tree, str(path), 'exec'), module.__dict__)
    return module


def check(path, load, revision):
    def write(title, target=path):
        target.write_text(json.dumps([{'id': 1, 'song_name': title}]))

    write('A')
    stamp = path.stat().st_mtime_ns
    first = load(str(path))
    assert first[0]['song_name'] == 'A'
    assert load(str(path)) is first
    before = revision(str(path))
    write('B')
    os.utime(path, ns=(stamp + 1_000_000,) * 2)
    second = load(str(path))
    assert second[0]['song_name'] == 'B' and second is not first
    assert revision(str(path)) != before
    assert load(str(path)) is second

    # Same byte length and same mtime, but a different published file.
    replacement = path.with_suffix('.next')
    write('A', replacement)
    os.utime(replacement, ns=(path.stat().st_mtime_ns,) * 2)
    replacement.replace(path)
    third = load(str(path))
    assert third[0]['song_name'] == 'A' and third is not second
    assert load(str(path)) is third


def main(root):
    path = root / 'song_data.json'
    shared = functions('taiko_bot.public_catalog_cache', ('revision', '_json', 'load_public_json'),
                       hashlib=hashlib, time=time)
    # Return the raw rows passed to Core, without implementing a grouping algorithm.
    reader = SimpleNamespace(build_group_maps=tuple)
    center = functions(CENTER + '.duplicate_versions',
                       ('_group_cache', '_build_group_cache', 'build_duplicate_song_groups', 'duplicate_identity_key'),
                       domain_identity=reader, SONG_DATA_PATH=path)
    client = functions(CLIENT, ('_group_cache', '_build_group_cache', '_load_song_data_mtime',
                                '_load_song_data_revision'), _identity=reader, SONG_DATA_PATH=path)
    # da2.catalog.enabled is real. The optional SQL backend must never be called here.
    with patch.dict(sys.modules, {shared.__name__: shared, center.__name__: center,
                                  'da2.slim.catalog': ModuleType('da2.slim.catalog')}):
        from da2 import catalog
        assert Path(catalog.__file__).resolve() == installed('da2.catalog')
        assert not catalog.enabled(path)
        check(path, shared.load_public_json, shared.revision)
        check(path, center._group_cache, shared.revision)
        for sub in ('b30_support', 'recommendation_support'):
            name = f'{CENTER}.{sub}.duplicate_versions'
            route = importlib.import_module(name)
            assert Path(route.__file__).resolve() == installed(name)
            assert route._group_cache is center._group_cache
            check(path, route._group_cache, shared.revision)
        check(path, client._group_cache, shared.revision)
        check(path, lambda p: client._load_song_data_mtime(p)[1], lambda p: client._load_song_data_mtime(p)[0])
        assert client._load_song_data_mtime(str(path)) is client._load_song_data_mtime(str(path))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR', os.environ.get('RUNNER_TEMP', '/var/tmp'))) as temp:
        with patch.dict(os.environ, TAIKO_COMPUTE_ONLY='1', TAIKO_RUNTIME_ROOT=temp, TAIKO_CENTER_ROOT=temp):
            main(Path(temp))
    print('Four installed wheel catalog revision loader units: PASS')
