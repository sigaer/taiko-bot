"""Bounded, read-only discovery of current local account score snapshots.

Descriptors contain private identities and paths and must stay in memory. Only
``summary`` is suitable for an anonymous coverage artifact. This reader never
opens histories, adopts legacy data, creates stores or recovers Publications.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat


MAX_CURRENT_BYTES = 64 * 1024**2


@dataclass(frozen=True, repr=False)
class SnapshotDescriptor:
    account_id: str
    kind: str
    path: Path
    root: Path
    score_sha256: str
    metadata: dict
    priority: int


@dataclass(repr=False)
class SnapshotSelection:
    descriptors: tuple
    summary: dict

    def account(self, account_id):
        """Select an authorized account without exposing an account listing."""
        return next((x for x in self.descriptors if x.account_id == str(account_id)), None)


def _plain_path(path, *, directory):
    """Reject symlinks in every ancestor, not just the final path component."""
    path = Path(path).absolute()
    for item in reversed((path, *path.parents)):
        mode = item.lstat().st_mode
        expected = stat.S_ISDIR if item != path or directory else stat.S_ISREG
        if not expected(mode):
            raise ValueError('Expected an existing plain local path')
    return path


def _publication_capture(root, path):
    from taiko_store.publication import PublicationStore, _identity
    from scripts.recommendation_pilot.real_owner_review import capture

    for directory in (root, root / '.taiko-publications', path,
                      path / 'objects', path / 'commits'):
        _plain_path(directory, directory=True)
    for filename in ('lock', 'committed.json'):
        _plain_path(path / filename, directory=False)
    # PublicationStore.__init__ calls _directory(), which creates missing paths.
    # Initialize only its reader fields, so even a concurrent removal cannot
    # turn this read into a directory creation. capture uses an existing rb lock.
    store = PublicationStore.__new__(PublicationStore)
    store.root, store.identity = root, _identity(path.name)
    store.base, store.objects, store.commits = path, path / 'objects', path / 'commits'
    store.max_file_bytes = MAX_CURRENT_BYTES
    store.max_history_files, store.max_history_bytes = 50_000, 2 * 1024**3
    store._mode, store._lease_token = None, None
    return capture(store)


def _legacy_capture(root, path):
    _plain_path(path, directory=False)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_CURRENT_BYTES:
            raise ValueError('Current snapshot is not a bounded plain file')
        raw = source.read(MAX_CURRENT_BYTES + 1)
        after = os.fstat(source.fileno())
    if (len(raw) > MAX_CURRENT_BYTES or
            (before.st_mtime_ns, before.st_ctime_ns, before.st_size) !=
            (after.st_mtime_ns, after.st_ctime_ns, after.st_size)):
        raise ValueError('Current snapshot changed during capture')
    from taiko_bot.catalog_identity import load_identity_map, normalize_score_payload
    payload = normalize_score_payload(json.loads(raw),
        load_identity_map(root.parent / 'songs/song_data.json'))
    return payload, dict(scoreSha256=sha256(raw).hexdigest(),
        fileTimes=dict(mtime=after.st_mtime, ctime=after.st_ctime),
        timeSemantics='Legacy current filesystem time, not play time')


def _has_publication_state(root, identity):
    """A constructor-created empty store is not an adopted Publication.

    Formal readers support legacy current files when there is no manifest.
    Retained objects/commits, pending intent or unknown entries distinguish an
    initialized/interrupted store from that ordinary uninitialized state.
    """
    managed_root = root / '.taiko-publications'
    if not managed_root.exists() and not managed_root.is_symlink():
        return False
    _plain_path(managed_root, directory=True)
    base = managed_root / identity
    if not base.exists() and not base.is_symlink():
        return False
    _plain_path(base, directory=True)
    for entry in base.iterdir():
        if entry.name == 'lock':
            _plain_path(entry, directory=False)
        elif entry.name in ('objects', 'commits'):
            _plain_path(entry, directory=True)
            if next(entry.iterdir(), None) is not None:
                return True
        else:
            return True
    return False


def _require_legacy_state(root, identity):
    if _has_publication_state(root, identity):
        raise ValueError('An initialized Publication cannot fall back to legacy current')


def _capture(root, kind, path):
    _plain_path(root, directory=True)
    name = path.name if kind == 'publication' else path.name[:-len('data.json')]
    if kind != 'publication':
        _require_legacy_state(root, name)
    payload, meta = (_publication_capture(root, path) if kind == 'publication'
                     else _legacy_capture(root, path))
    if not isinstance(payload, dict) or not isinstance(payload.get('songs'), list):
        raise ValueError('A complete current snapshot is required')
    flags = payload.get('_meta')
    if isinstance(flags, dict) and flags.get('full') is False:
        raise ValueError('Delta snapshots are not current PB inputs')
    profile = payload.get('profile')
    uid = str(profile.get('userid', '')) if isinstance(profile, dict) else ''
    if not uid.isascii() or not uid.isdecimal() or int(uid) <= 0:
        raise ValueError('Current snapshot has no verified account identity')
    if name.isdecimal() and name != uid:
        raise ValueError('Numeric source identity does not match profile')
    if kind != 'publication':
        # Recheck after capturing bytes, also checking a nickname's verified
        # account. Concurrent adoption is never silently treated as legacy.
        _require_legacy_state(root, name)
        _require_legacy_state(root, uid)
    return payload, uid, meta


def discover_userdata(root):
    """First pass: retain small descriptors, never all players' score payloads.

    An initialized numeric managed store reserves that account even when its
    current state is invalid/pending. Constructor-created empty stores retain
    formal legacy-reader semantics. Equal-priority conflicts isolate an account.
    """
    root = _plain_path(root, directory=True)
    counts, candidates = Counter(), defaultdict(list)
    managed_root = root / '.taiko-publications'
    managed = []
    if managed_root.exists() or managed_root.is_symlink():
        _plain_path(managed_root, directory=True)
        for path in sorted(managed_root.iterdir()):
            try:
                initialized = _has_publication_state(root, path.name)
            except (OSError, ValueError):
                initialized = True
            if initialized:
                managed.append(path)
            else:
                counts['uninitializedPublicationDirectories'] += 1
    managed_names = {p.name for p in managed}
    reserved = {name for name in managed_names if name.isascii() and name.isdecimal()}
    valid_canonical_managed = set()
    for kind, paths in (('publication', managed),
                        ('legacy_current', sorted(root.glob('*data.json')))):
        for path in paths:
            name = path.name if kind == 'publication' else path.name[:-len('data.json')]
            if kind == 'legacy_current' and name in managed_names:
                counts['managedProjectionNotRecounted'] += 1
                continue
            counts[kind + 'Examined'] += 1
            try:
                payload, uid, meta = _capture(root, kind, path)
                priority = (0 if kind == 'publication' else 2) + (name != uid)
                descriptor = SnapshotDescriptor(uid, kind, path, root,
                    meta['scoreSha256'], meta, priority)
                candidates[uid].append(descriptor)
                if kind == 'publication' and name == uid:
                    valid_canonical_managed.add(uid)
                del payload
            except Exception as exc:
                counts['sourceExcluded_' + type(exc).__name__] += 1
    selected = []
    for uid, entries in candidates.items():
        if uid in reserved and uid not in valid_canonical_managed:
            counts['invalidManagedAccountExcluded'] += 1
            continue
        best = min(x.priority for x in entries)
        choices = [x for x in entries if x.priority == best]
        if len({x.score_sha256 for x in choices}) != 1:
            counts['conflictingAccountExcluded'] += 1
            continue
        selected.append(choices[0])
        counts['aliasOrSecondarySourceNotRecounted'] += len(entries) - 1
    counts['selectedAccounts'] = len(selected)
    for descriptor in selected:
        counts[descriptor.kind + 'Selected'] += 1
    times = [x.metadata['fileTimes'].get('mtime') for x in selected]
    times = [x for x in times if type(x) in (int, float)]
    return SnapshotSelection(tuple(selected), dict(counts=dict(counts),
        sourceMtimeRangeUnixSeconds=[min(times), max(times)] if times else None,
        timeSemantics='Current source filesystem timestamps, not play times; per-account snapshots can have different ages',
        observationUnit='One latest valid local full PB snapshot per verified profile.userid',
        historiesRead=0, publicationRecovery=False))


def read_selected(descriptor):
    """Second pass: reject changed bytes, account identity or Publication anchor."""
    payload, uid, meta = _capture(descriptor.root, descriptor.kind, descriptor.path)
    if (uid != descriptor.account_id or meta['scoreSha256'] != descriptor.score_sha256
            or meta.get('publication') != descriptor.metadata.get('publication')
            or meta.get('fileTimes') != descriptor.metadata.get('fileTimes')):
        raise ValueError('Selected snapshot changed after discovery')
    return payload, meta


def iter_snapshots(selection):
    """Yield one payload at a time; failures are anonymous aggregate counters."""
    counts = selection.summary['counts']
    for descriptor in selection.descriptors:
        try:
            payload, _ = read_selected(descriptor)
        except Exception as exc:
            key = 'secondPassExcluded_' + type(exc).__name__
            counts[key] = counts.get(key, 0) + 1
            continue
        counts['capturedAccounts'] = counts.get('capturedAccounts', 0) + 1
        yield descriptor, payload
