"""Center-only, request-local native grant. All business state stays with its owner."""
from contextlib import contextmanager, ExitStack, nullcontext
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import json
import marshal
import os
from pathlib import Path
from types import MappingProxyType

from taiko_bot.runtime.request_timing import count, measured, phase
from taiko_bot.catalog_identity import canonical_song_id, load_identity_map, normalize_score_payload
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.inputs import catalog_reads, revision
from taiko_store.publication import PublicationError, PublicationStore
from .native_history import EvidenceSeries
from .native_rows import ChartRows
from .request_slots import pooled_bot

_ISSUER = object()


def _committed():
    """Never let a fence read through a snapshot that a caller still has open."""
    if "TAIKO_DA2_RUN_ID" not in os.environ:
        return nullcontext()
    from da2.runtime import current
    return current()


class NativeReadError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _lineage(current, binding):
    meta = current.get("_meta") or {}
    if not isinstance(meta, dict):
        raise NativeReadError("unavailable")
    source = meta.get("source") or "unknown"
    accounts = {str(meta[key]) for key in ("source_account", "sourceAccount") if meta.get(key)}
    if (source in ("wahlap", "hiroba", "manual") and source != binding.source
            or accounts and accounts != {binding.player_id}):
        raise NativeReadError("changed")
    account = binding.player_id if accounts else ""
    for key in ("merge_topology", "mergeTopology", "member_ids"):
        if key in meta and (not isinstance(meta[key], list) or meta[key]):
            raise NativeReadError("merged")
    return source, str(account), ()


def _decoder_aliases(userdata, songs):
    decoder = userdata.parent / "songs" / "song_data.json"
    aliases = load_identity_map(decoder)
    authority = songs / "song_data.json"
    if decoder != authority and aliases != load_identity_map(authority):
        raise NativeReadError("changed")
    return aliases


def _legacy_identities(view):
    repo = getattr(view.store, 'repository', None)
    return repo.current_identity_rows(view.manifest) if repo is not None else ()


def _object_signature(view):
    # ScoreReadView verifies this object's bytes against the SHA-256 reference.
    # Check its inode and modification metadata around that read and through
    # commit, even if an out-of-protocol writer ignores the shared lease.
    reference = view.manifest["files"].get("current")
    if reference is None:
        raise NativeReadError("unavailable")
    if getattr(view.store, 'repository', None) is not None:
        return view.manifest['commitId'], reference['sha256'], reference['bytes'], _legacy_identities(view)
    info = (view.store.objects / reference["sha256"]).lstat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _chart_identities(raw, aliases):
    identities, duplicates = {}, set()
    for row in raw.get("songs") or ():
        if not isinstance(row, dict):
            continue
        physical, course = row.get("song_no", row.get("song_id")), row.get("level")
        if type(physical) is not int:
            physical = canonical_song_id(physical, {})
        if type(course) is not int or course < 0:
            level = str(course).strip()
            if not level.isascii() or not level.isdecimal():
                continue
            course = int(level)
        if type(physical) is not int:
            continue
        canonical = aliases.get(physical, physical)
        chart = f"song:{canonical}:course:{course}"
        if 'song_id' in row and 'song_no' in row:
            other = canonical_song_id(row['song_id'], {})
            if other != physical:
                duplicates.add(chart)
                if type(other) is int:
                    duplicates.add(f"song:{aliases.get(other, other)}:course:{course}")
        if chart in identities or row.get('_duplicate_chart') or row.get('side', 'single') not in (None, 'single'):
            duplicates.add(chart)
        identities[chart] = chart if canonical == physical else f"song:{physical}:course:{course}"
    for chart in duplicates:
        identities.pop(chart, None)
    return frozenset(duplicates), MappingProxyType(identities)


@measured("makina.score_object")
def _scores(view, aliases):
    count("score_objects")
    raw = json.loads(view.current_raw())
    if not isinstance(raw, dict) or not isinstance(raw.get("songs"), list):
        raise NativeReadError("unavailable")
    # Use ScoreReadView's canonical decoder contract. Preserve ambiguity from
    # raw records before that projection resolves a legacy/current collision.
    duplicates, raw_chart_ids = _chart_identities(raw, aliases)
    if legacy := _legacy_identities(view):
        conflicts, submitted = _chart_identities({'songs': legacy}, aliases)
        # A catalog can gain this course before the next pull rebuilds
        # chart_score. Its original observation rules out an empty baseline,
        # but cannot replace a live, mapped score in the grant.
        conflicts |= submitted.keys() - raw_chart_ids.keys()
        if conflicts:
            duplicates |= conflicts
            raw_chart_ids = MappingProxyType({k: v for k, v in raw_chart_ids.items() if k not in conflicts})
    return normalize_score_payload(raw, aliases), duplicates, raw_chart_ids, raw


def _chart_proofs(root, player_id, lineage, view, current, raw_chart_ids):
    if root is None or lineage != ("hiroba", player_id, ()):
        return {}
    from .hiroba_receipts import read_proofs

    return read_proofs(root, player_id, view.manifest, current, raw_chart_ids)


def _projection_stamp(current):
    # The JSON decoder produces plain builtins. Compare their exact types
    # and values, including 0 vs False vs 0.0, without re-sorting all row
    # keys at every fence. No binary representation is loaded or stored.
    # This digest exists only for this issued grant in this process.
    return sha256(marshal.dumps(current, 4)).digest()


@dataclass(frozen=True)
class NativeGrant:
    player_id: str
    source: str
    binding_observation: str
    publication_id: str
    sequence: int
    previous_publication_id: str | None
    fingerprint: str
    catalog_revision: str
    lineage: tuple
    eligible: frozenset
    titles: object = field(repr=False)
    # Selection and projection must share the immutable regional shelf.
    # A later catalog change is rejected by verify(), not drawn into an
    # earlier page after its final business transaction has already closed.
    display_charts: object = field(repr=False)
    ambiguous_charts: frozenset = field(repr=False)
    raw_chart_ids: object = field(repr=False)
    chart_proofs: dict = field(repr=False)
    current: dict = field(repr=False)
    _view: object = field(repr=False)
    _object_signature: tuple = field(repr=False)
    _binding: object = field(repr=False)
    _songs: Path = field(repr=False)
    _makina_root: Path | None = field(repr=False)
    _batch: BatchStore | None = field(repr=False)
    _issuer: object = field(repr=False)
    binding_revision: str = field(default='', repr=False)
    _normalized: bool = field(default=False, repr=False)
    uncertain_charts: frozenset = field(default=frozenset(), repr=False)
    _series: EvidenceSeries = field(default_factory=EvidenceSeries, init=False, repr=False)
    _score_rows: ChartRows | None = field(default=None, init=False, repr=False)
    _captured_actions: tuple | None = field(default=None, init=False, repr=False)
    _fence: dict = field(default_factory=lambda: dict(depth=0, owed=False), init=False, repr=False)

    def __post_init__(self):
        self._fence['seal'] = self.fingerprint, _projection_stamp(self.current)

    @property
    def score_object(self):
        return self._view.manifest["files"]["current"]["sha256"]

    def _issued(self, player_id):
        # The lease registers this exact issued instance. A dataclass copy
        # carrying an altered fingerprint or shelf cannot inherit the grant.
        if (self._issuer is not _ISSUER or player_id not in (None, self.player_id)
                or getattr(self._view, "_makina_grant", None) is not self):
            raise PermissionError("foreign native grant")

    def _score_command(self):
        """Keep the same source lease but no snapshot across transport waits."""
        repo = getattr(self._view.store, "repository", None)
        if repo is not None and repo.stream_reads and repo.cursor is None:
            return repo.read_command()
        return nullcontext()

    @contextmanager
    def fenced(self):
        """Let one closing fence cover the reads inside a block whose result is discarded if it fails.

        Only verify_read() is deferred, never verify(). A block that ends with an
        uncovered read is verified here, before its caller receives anything.
        """
        with self._score_command():
            self._fence["depth"] += 1
            try:
                yield
                if self._fence["depth"] == 1 and self._fence["owed"]:
                    self.verify()
            finally:
                self._fence["depth"] -= 1

    def verify_read(self, player_id=None):
        """Check a read, not a write or a send. Outside fenced() this is a complete verification."""
        if not self._fence["depth"]:
            return self.verify(player_id)
        self._issued(player_id)
        self._fence["owed"] = True
        try:
            self._view.publication
        except PublicationError as error:
            raise NativeReadError("changed") from error

    def verify(self, player_id=None):
        count("grant_verifications")
        self._issued(player_id)
        with _committed(), self._score_command():
            self._verify(player_id)
        if player_id is None:
            self._fence["owed"] = False

    def _verify(self, player_id):
        binding = self._binding()
        try:
            # PublicationStore validates committed.json against the immutable receipt,
            # and checks that this view still has its original kernel lease.
            publication = self._view.publication
            if self._view.store.root.parent / "songs" != self._songs:
                _decoder_aliases(self._view.store.root, self._songs)
            live = self._view.store.reader()
            if (getattr(binding, 'revision', '') != self.binding_revision
                    or binding.observation != self.binding_observation or binding.player_id != self.player_id
                    or binding.source != self.source or live.manifest != self._view.manifest
                    or _object_signature(self._view) != self._object_signature
                    or publication != {"sequence": self.sequence, "commitId": self.publication_id}
                    or revision(self._songs) != self.catalog_revision):
                raise NativeReadError("changed")
        except (OSError, ValueError, PublicationError) as error:
            raise NativeReadError("changed") from error

        # BatchStore uses immutable identity fields only. Score consumption and
        # the final transaction/send fence also check the in-memory projection.
        if player_id is None:
            try:
                stamp = self.fingerprint, _projection_stamp(self.current)
                if stamp != self._fence['seal']:
                    # Aliasing or key order can change without altering the
                    # canonical document. Keep the original JSON contract.
                    if digest(self.current) != self.fingerprint:
                        raise NativeReadError('changed')
                    self._fence['seal'] = stamp
            except (TypeError, ValueError, OverflowError) as error:
                raise NativeReadError('changed') from error

    @property
    def chart_rows(self):
        if self._score_rows is None:
            self.verify_read()
            object.__setattr__(self, '_score_rows', ChartRows(self.current))
        return self._score_rows

    def chart_input(self, chart_ids):
        return self.chart_rows.select(chart_ids)

    def actions(self):
        if self._captured_actions is None:
            from .recommendations import actions
            cards = actions(self, self._batch) if self._batch else ()
            object.__setattr__(self, "_captured_actions", cards)
        else:
            self.verify_read()
        return deepcopy(self._captured_actions)

    def retain_practice(self, charts):
        from .durable_history import enroll
        enroll(self, charts)

    def evidence_series(self, anchor_seq, anchor_publication, charts):
        self.verify_read()
        try:
            return self._series.read(self, self._view, anchor_seq, anchor_publication, charts)
        finally:
            self.verify_read()

    def action_status(self, action):
        if self._batch is None:
            self.verify_read(self.player_id)
            return "missing"
        return self._batch.makina_action_status(self, action)

    def action_statuses(self, actions):
        if self._batch:
            return self._batch.makina_action_statuses(self, actions)
        self.verify_read(self.player_id)
        return {digest(action): "missing" for action in actions}

    def deliver(self, batch_id, action_ids):
        """Transport must have confirmed this exact subset from actions()."""
        self.verify()
        ids = frozenset(action_ids)
        displayed = {a["actionId"] for a in self._captured_actions or () if a["batchId"] == batch_id}
        if not self._batch or not ids or not ids <= displayed:
            raise PermissionError("receipt is outside the captured display")
        self._batch.deliver(batch_id, ids)


class NativeReader:
    def __init__(self, provider, userdata_root, songs_root, batch_root=None, makina_root=None):
        self.provider = provider
        self.userdata = Path(userdata_root)
        self.songs = Path(songs_root)
        self.batches = Path(batch_root) if batch_root is not None else None
        self.makina_root = Path(makina_root) if makina_root is not None else None

    @contextmanager
    def grant(self, actor, *, delivery=False):
        # The adapter's authenticated actor is the only identity input.
        with phase("makina.binding"):
            binding = self.provider.native_binding(actor)
        with ExitStack() as stack, ExitStack() as opening:
            try:
                store = PublicationStore(self.userdata, binding.player_id, read_only=True, lock_timeout=2)
                if store.repository is not None:
                    # Makina uses the current receipt and explicitly verified parents,
                    # never the index of every history file for the account.
                    store.repository.current_only = True
                    # Only an asynchronous bot delivery can wait on rendering
                    # or a remote transport. Keep the source's shared session
                    # lock until the grant closes, with short read commands.
                    store.repository.stream_reads = delivery and pooled_bot()
                stack.enter_context(store.shared())
                if store.repository is not None and store.repository.stream_reads:
                    opening.enter_context(store.repository.read_command(opening=True))
                with phase("makina.publication"):
                    view = store.reader()
                publication = view.publication
                if publication is None:
                    raise NativeReadError("unavailable")
                if "dependencyHash" in view.manifest:
                    raise NativeReadError("merged")
                object_signature = _object_signature(view)
                with phase("makina.catalog"), catalog_reads():
                    catalog_revision = revision(self.songs)
                    aliases = _decoder_aliases(self.userdata, self.songs)
                    from .display_catalog import snapshot
                    catalog = snapshot(self.songs, catalog_revision, binding.source)
                current, duplicates, raw_chart_ids, raw = _scores(view, aliases)
                lineage = _lineage(current, binding)
                proofs = _chart_proofs(self.makina_root, binding.player_id, lineage, view, current, raw_chart_ids)
                # SLIM builds its live projection with canonical_bytes, the
                # exact JSON contract of digest(). current_raw already verified
                # the bytes. A normalized projection or file has its own digest.
                fingerprint = (view.manifest["files"]["current"]["sha256"]
                               if store.repository is not None and current is raw else digest(current))
                grant = NativeGrant(
                    binding.player_id, binding.source, binding.observation,
                    publication["commitId"], publication["sequence"], view.manifest.get("previousCommitId"),
                    fingerprint, catalog_revision, lineage, catalog.eligible, catalog.titles, catalog.charts,
                    duplicates, raw_chart_ids, proofs,
                    current, view, object_signature, lambda: self.provider.native_binding(actor), self.songs, self.makina_root,
                    BatchStore(self.batches, binding.player_id, makina_root=self.makina_root) if self.batches else None, _ISSUER,
                    binding_revision=getattr(binding, 'revision', ''), _normalized=current is not raw, uncertain_charts=catalog.uncertain,
                )
                view._makina_grant = grant
                stack.callback(delattr, view, "_makina_grant")
                grant.verify()
                opening.close()
            except (OSError, ValueError, KeyError, TypeError, PublicationError) as error:
                raise NativeReadError("unavailable") from error
            yield grant
            grant.verify()
