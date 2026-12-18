"""Process-local parsed public inputs; enabled only in the calculation worker.

Cached values are borrowed for reading. Consumers copy the branches they change.
Player inputs and prediction results must never be passed to this cache.
"""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from pathlib import Path
import zlib


_active = ContextVar('recommendation_public_materials', default=None)


def file_stamp(path):
    from da2 import catalog
    if catalog.enabled(path):
        return catalog.stamp(path)
    if catalog.run_id():
        from da2 import compute
        return compute.stamp(path)
    stat = Path(path).stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=64)
def content_revision(path, stamp):
    """Hash once per file identity; gzip headers do not change parsed content."""
    from da2.runtime import run_id
    if run_id():
        return 'sha256:' + stamp[2]
    hasher = sha256()
    try:
        with (gzip.open if path.suffix == '.gz' else open)(path, 'rb') as stream:
            for block in iter(lambda: stream.read(1 << 20), b''):
                hasher.update(block)
    except FileNotFoundError:
        raise
    except (OSError, EOFError, zlib.error):
        return ['unreadable', list(stamp)]
    return 'sha256:' + hasher.hexdigest()


def revision(path):
    from da2 import catalog
    if catalog.enabled(path):
        return 'sha256:' + catalog.stamp(path)[2]
    return content_revision(path, file_stamp(path))


class PublicMaterials:
    def __init__(self):
        self.entries = OrderedDict()

    @contextmanager
    def activate(self):
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)

    def _read(self, kind, paths, revisions, reader):
        # The immutable seed may be an exact snapshot of the primary. Share
        # only a previously validated structure with identical decompressed
        # bytes (including header and footer), never an unreadable stamp.
        if (kind == 'structure' and len(paths) == 1 and paths[0].suffix == '.gz'
                and isinstance(revisions[0], str)):
            for (cached_kind, sources), (hashes, value) in self.entries.items():
                if cached_kind == kind and hashes == revisions and sources[0].suffix == '.gz':
                    return value
        return reader()

    def load(self, kind, paths, reader):
        paths = tuple(Path(path).absolute() for path in paths)
        key = kind, paths
        revisions = tuple(revision(path) for path in paths)
        entry = self.entries.get(key)
        if entry is None or entry[0] != revisions:
            value = self._read(kind, paths, revisions, reader)
            if revisions != tuple(revision(path) for path in paths):
                raise ValueError('public recommendation input changed while reading')
            self.entries[key] = revisions, value
        self.entries.move_to_end(key)
        while len(self.entries) > 24:
            self.entries.popitem(last=False)
        return self.entries[key][1]


def load(kind, paths, reader):
    cache = _active.get()
    return reader() if cache is None else cache.load(kind, paths, reader)


def read_json(path):
    from da2 import catalog
    if catalog.enabled(path):
        return catalog.read(path)
    if catalog.run_id():
        from da2 import compute
        return load('json', (path,), lambda: compute.document(path))
    path = Path(path)

    def read():
        with path.open(encoding='utf-8') as stream:
            return json.load(stream)

    return load('json', (path,), read)
