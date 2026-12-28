"""One revisioned search snapshot per process; request pins outlive replacement.

The cache owns one finite catalog, not unbounded roots/profiles or query keys.
Each unpinned acquisition stats both inputs (including inode/ctime), with a
30-second hash backstop for same-tick in-place rewrites. Build under a writer
lock and publish one frozen object only after a stable read. Only file-backed profiles may retain a previous valid snapshot.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from types import MappingProxyType
import hashlib
import json
import logging
from pathlib import Path
from threading import Lock
from time import monotonic

from sakura_taiko_core.chart.availability import is_chart_level_available
from taiko_application.query import SongQueryContext, query_music
from taiko_application.query.song_index import SongIndex, build_song_index
from taiko_application.query.song_matching import normalize_song_query
from taiko_bot.catalog_identity import identity_map
from .version_labels import build_version_labels

_logger = logging.getLogger(__name__)


class CatalogChangedError(ValueError):
    """Retry on the next request, even if the writer has now stopped."""


@dataclass(frozen=True)
class CatalogSnapshot:
    key: tuple
    revision: str
    signatures: tuple
    index: SongIndex
    legacy: MappingProxyType
    aliases: MappingProxyType
    inner_oni_ids: frozenset[int]
    version_labels: MappingProxyType

    def inner_oni_matches(self, rows, mode):
        """Filter the winning results without triggering another fuzzy search."""
        matches = []
        for row in rows:
            try:
                sid = int(row[0])
            except (TypeError, ValueError):
                continue
            if sid in self.inner_oni_ids:
                matches.append(row)
                continue
            # Center collapses same-title versions before returning search hits.
            group = self.index.groups_by_id.get(sid)
            if mode != 'exact_id' and group:
                for version in group.ids:
                    if version in self.inner_oni_ids:
                        matches.append([version, self.index.id_to_title[version], *row[2:]])
                        break
        return matches

    def song_id(self, value):
        sid = int(value)
        return self.legacy.get(sid, sid)

    def query(self, text, similarity, **options):
        token = normalize_song_query(text or '').removeprefix('id')
        if token.isdecimal() and int(token) in self.legacy:
            text = f'id{self.song_id(token)}'
        return query_music(SongQueryContext(songs=(), aliases=(), groups_by_id={},
            groups_by_title={}, similarity=similarity, query=text, index=self.index, **options))


def dataset(path):
    from da2 import catalog
    if catalog.enabled(path):
        return catalog.read(path)
    return json.loads(path.read_text(encoding="utf-8"))


def _signature(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _search_snapshot(key, revision, signature, songs, aliases, profile):
    _validate(songs, aliases)
    if profile == 'client':
        from sakura_taiko_core.chart.visibility import is_song_publicly_visible, normalize_song_id
        songs = [row for row in songs if is_song_publicly_visible(row)]
        visible_ids = {normalize_song_id(row.get('id')) for row in songs}
        visible_ids.discard(None)
        aliases = [row for row in aliases if normalize_song_id(row.get('id')) in visible_ids]
    legacy = identity_map(songs) if profile == 'center' else {}
    # Aliases can still be filed under a former ID. Fold their targets, not
    # their spelling. Ambiguous aliases retain all distinct candidate songs.
    lookup, aligned = {}, []
    for row in aliases:
        raw = str(row.get('id', ''))
        if not raw.isdecimal():
            aligned.append(row)
            continue
        sid = legacy.get(int(raw), int(raw))
        aligned.append({**row, 'id': sid} if sid != int(raw) else row)
        title, values = lookup.get(sid, ('', ()))
        values = tuple(dict.fromkeys((*values, *(row.get('aliases') or ()))))
        lookup[sid] = (title or row.get('song_name_jp') or '', values)
    index = build_song_index(songs, aligned, collapse_versions=profile == 'center')
    inner_oni_ids = frozenset(int(row['id']) for row in songs if is_chart_level_available(row, 5))
    return CatalogSnapshot(key, revision, signature, index, MappingProxyType(legacy),
                           MappingProxyType(lookup), inner_oni_ids,
                           MappingProxyType(build_version_labels(songs, index.id_to_title)))


def _validate(songs, aliases):
    if not songs or not isinstance(songs, list) or not isinstance(aliases, list):
        raise ValueError('song catalogs must be arrays')
    for row in songs:
        if not isinstance(row, dict):
            raise ValueError('invalid song row')
        try:
            int(row.get('id'))
        except (TypeError, ValueError, OverflowError):
            raise ValueError('invalid song ID') from None
        if any(row.get(key) is not None and not isinstance(row[key], str)
               for key in ('song_name', 'song_name_jp', 'type')):
            raise ValueError('invalid song metadata')
    for row in aliases:
        if not isinstance(row, dict) or (row.get('aliases') is not None and not isinstance(row['aliases'], list)):
            raise ValueError('invalid alias row')
        if any(not isinstance(value, str) for value in row.get('aliases') or []):
            raise ValueError('invalid alias value')
        if row.get('song_name_jp') is not None and not isinstance(row['song_name_jp'], str):
            raise ValueError('invalid alias title')


class CatalogStore:
    def __init__(self):
        self._snapshot = None
        self._failed = None
        self._lock = Lock()
        self.loads = 0
        self.failures = 0
        self._verify_after = 0.0

    def get(self, songs_path, aliases_path, profile):
        paths = Path(songs_path), Path(aliases_path)
        from da2 import catalog
        file_backed = not catalog.run_id()

        def signatures():
            return tuple(_signature(path) for path in paths) if file_backed else catalog.stamps(paths)

        key = (*paths, profile)
        # Serialize reads/rebuilds; no reader can observe half of a replacement.
        with self._lock:
            now = monotonic()
            old = self._snapshot if self._snapshot and self._snapshot.key == key else None
            signature = None
            try:
                signature = signatures()
                if old and old.signatures == signature and (not file_backed or now < self._verify_after):
                    return old
                if file_backed and old and self._failed == (key, signature) and now < self._verify_after:
                    return old
                for _ in range(2):
                    if file_backed:
                        data = [path.read_bytes() for path in paths]
                        hashes = [hashlib.sha256(payload).hexdigest() for payload in data]
                    else:
                        hashes = [stamp[-1] for stamp in signature]
                    revision = hashlib.sha256(f'{profile}:{hashes[0]}:{hashes[1]}'.encode()).hexdigest()
                    if old and old.revision == revision:
                        snapshot = old if old.signatures == signature else replace(old, signatures=signature)
                    else:
                        songs, aliases = map(json.loads, data) if file_backed else map(catalog.read, paths)
                        snapshot = _search_snapshot(key, revision, signature, songs, aliases, profile)
                    after = signatures()
                    if after == signature:
                        self._snapshot = snapshot
                        self._failed = None
                        self._verify_after = now + 30.0
                        if not old or old.revision != revision:
                            self.loads += 1
                        return snapshot
                    signature = after
                raise CatalogChangedError('song catalogs changed during preparation')
            except Exception as error:
                # Preparation can fail as well as file IO/JSON decoding. Never
                # replace last-good with a partially prepared generation.
                self.failures += 1
                failed = key, signature
                if self._failed != failed:
                    _logger.warning('Song catalog reload failed (%s); last-good=%s', type(error).__name__, old is not None)
                self._failed = None if isinstance(error, CatalogChangedError) else failed
                self._verify_after = now + 30.0
                if file_backed and old is not None:
                    return old
                raise


_store = CatalogStore()
_pinned: ContextVar[CatalogSnapshot | None] = ContextVar('public_song_catalog', default=None)
_in_request: ContextVar[bool] = ContextVar('public_song_request', default=False)


def get_snapshot(*, profile=None):
    from . import config
    mode = profile or config.profile()
    base = config.root() / 'songs'
    key = (base/'song_data.json', base/'song_alias.json', mode)
    current = _pinned.get()
    if current is not None and current.key == key:
        return current
    snapshot = _store.get(*key)
    if _in_request.get():
        _pinned.set(snapshot)
    return snapshot


@contextmanager
def catalog_request():
    # Acquire lazily inside execute_song's existing query-error handling. Nested
    # prefix resolution shares the enclosing command's pin, including brief().
    if _in_request.get():
        yield
        return
    token = _pinned.set(None)
    request_token = _in_request.set(True)
    try:
        yield
    finally:
        _pinned.reset(token)
        _in_request.reset(request_token)
