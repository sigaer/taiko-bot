"""An in-memory index of physical chart files, independent of Bot identities."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import PurePosixPath
import stat

from taiko_application.query.song_matching import normalize_song_query

from .blocks import inspect_blocks
from .files import digest, directory_fd, registered_stream, signature

PARSE_LIMIT = 2 << 20
TITLE_KEYS = {'TITLE', 'TITLEJA', 'TITLEZH', 'TITLEEN', 'TITLEZH_CN', 'TITLEZH_TW'}


@dataclass(frozen=True)
class ChartFile:
    key: str
    sha: str
    stamp: tuple
    titles: tuple
    blocks: tuple
    issue: str | None

    @property
    def file_id(self):
        return f'tja:{self.key}:{self.sha}'


def inspect_file(root, source, relative):
    titles, blocks, issue = (), (), None
    with registered_stream(root, relative) as (stream, st):
        if st.st_size > PARSE_LIMIT:
            hasher = sha256()
            remaining = st.st_size
            while remaining:
                chunk = stream.read(min(remaining, 65536))
                if not chunk:
                    raise ValueError('unstable TJA length')
                hasher.update(chunk)
                remaining -= len(chunk)
            sha, issue = hasher.hexdigest(), 'TJA_BLOCK_SCAN_SIZE_LIMIT'
        else:
            raw = stream.read(st.st_size + 1)
            if len(raw) != st.st_size:
                raise ValueError('unstable TJA length')
            sha = digest(raw)
            try:
                try:
                    text = raw.decode('utf-8-sig')
                except UnicodeDecodeError:
                    text = raw.decode('cp932')
                titles = tuple(dict.fromkeys(value.strip() for line in text.splitlines()
                    for key, sep, value in [line.partition('//')[0].partition(':')]
                    if sep and key.strip().upper() in TITLE_KEYS and value.strip()))
                blocks = tuple(inspect_blocks(raw, titles))
                if not blocks:
                    issue = 'NO_VERIFIED_BLOCKS'
            except UnicodeError:
                issue = 'UNSUPPORTED_TJA_ENCODING'
            except ValueError as exc:
                issue = 'UNSUPPORTED_TJA_SEMANTICS: ' + str(exc)
    key = digest(os.fsencode(source + '/' + relative))
    return ChartFile(key, sha, signature(st), titles, blocks, issue)


def raise_error(error):
    raise error


class FileIndex:
    def __init__(self, roots):
        self.roots = dict(zip(('ese', 'ourtaiko'), roots, strict=True))
        self.files = {}
        self.by_key = {}

    def refresh(self):
        updated = {}
        for source, root in self.roots.items():
            with directory_fd(root) as parent:
                for base, dirs, names, fd in os.fwalk('.', dir_fd=parent, onerror=raise_error):
                    dirs.sort()
                    for name in sorted(names):
                        if not name.lower().endswith('.tja'):
                            continue
                        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        if not stat.S_ISREG(st.st_mode):
                            continue
                        relative = (PurePosixPath(base) / name).as_posix()
                        location = source, relative
                        entry = self.files.get(location)
                        if entry is None or entry.stamp != signature(st):
                            entry = inspect_file(root, source, relative)
                            if entry.stamp != signature(st):
                                raise ValueError('changed during index scan')
                        updated[location] = entry
        self.files = updated
        self.by_key = {entry.key: loc for loc, entry in updated.items()}

    def verified(self, location):
        source, relative = location
        current = inspect_file(self.roots[source], source, relative)
        if current != self.files[location]:
            raise ValueError('TJA changed since indexing')
        return current

    def search(self, query):
        needle = normalize_song_query(query)
        if not needle:
            return
        for location, entry in self.files.items():
            name = PurePosixPath(location[1])
            terms = (*entry.titles, name.stem, name.name)
            if any(needle in normalize_song_query(term) for term in terms):
                yield location
