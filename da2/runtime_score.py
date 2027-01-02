"""The PublicationStore adapter for one PostgreSQL-owned slim source.

Current score state lives in da2_slim.chart_score.  The adapter keeps the
pipe/store protocol for existing Bot/Viewer callers, but no request reads or
writes the old publication chain, compact score rows or typed EAV tree.
"""

import pickle
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from time import time_ns
from uuid import NAMESPACE_URL, uuid5, uuid4

from taiko_store.publication import PublicationError, _json

from . import events, runtime, score_wakeup
from .slim import repository as slim
from .slim.score import canonical_bytes, projection_matches


def locked_song_keys(user_id):
    with runtime.session("score", readonly=True) as cursor:
        cursor.execute(
            "SELECT song_no, level FROM score.web_song_locks WHERE taiko_id=%s AND is_locked=1",
            (str(user_id),),
        )
        return set(cursor.fetchall())


def _copy(document):
    """A private copy for a caller that may change it; far cheaper than deepcopy."""
    return pickle.loads(pickle.dumps(document, pickle.HIGHEST_PROTOCOL))


class PostgresScoreRepository:
    def __init__(self, store):
        self.store = store
        self.run = runtime.run_id()
        if not self.run:
            raise PublicationError("PostgreSQL run is required")
        self.identity = store.identity
        self.scope = (self.run, "score/" + sha256(self.identity.encode()).hexdigest(), self.identity)
        self.cursor = None
        self.stages = {}
        self.bridge = False
        self.stream_reads = False
        self.current_only = False
        self._reader_connection = None
        self.wahlap_actor = None
        self.viewer_owner = None
        self.proxy_actor = None
        self.public_token = None
        self.hiroba_actor = None
        self.merged_owner = None
        self.sealed = None
        self.deleted = False
        self._known = None
        self._parent_object = None

    def _current_token(self):
        """Only the source and its current receipt contribute to the reduced read view.

        The source lock and transaction cover the score projection, as for
        state_token. Parent reads independently validate their object digests.
        """
        self.cursor.execute(
            """SELECT s.xmin::text,s.ctid::text,p.xmin::text,p.ctid::text
               FROM da2_slim.score_source s LEFT JOIN da2_slim.score_snapshot p
               ON p.source_id=s.id AND p.snapshot_key=s.last_snapshot_key WHERE s.id=%s""",
            (self.identity,),
        )
        return self.cursor.fetchone()

    def current_identity_rows(self, manifest):
        """Supplement a pre-upgrade head whose chart table discarded conflicting rows."""
        if not self.current_only or not self._known or not self.cursor:
            return ()
        state = self._known[1]
        if not state.manifest or state.manifest['commitId'] != manifest['commitId']:
            return ()  # Parent views already read the original document.
        return getattr(state, 'legacy_identity_rows', ())

    def _state(self):
        """The current manifest and document, rebuilt only when their rows have changed.

        One update asks for the manifest about a dozen times.  The row versions are
        compared inside the caller's own transaction, so a write made there or
        committed elsewhere is always seen.
        """
        token = self._current_token() if self.current_only else slim.state_token(self.cursor, self.identity)
        if self._known is None or self._known[0] != token:
            self._known = token, slim.state(self.cursor, self.identity, include_history=not self.current_only)
        return self._known[1]

    @contextmanager
    def _read_stream(self):
        """Keep the shared source lock, without holding a snapshot across pipe waits."""
        from .db import transaction

        with runtime.dedicated("score") as conn:
            with transaction(conn, "score") as cur:
                cur.execute("SELECT set_config('lock_timeout',%s,true)",
                            (f"{max(1, int(self.store.lock_timeout * 1000))}ms",))
                cur.execute("SELECT pg_advisory_lock_shared(hashtextextended(%s,0))",
                            (f"score/{self.run}/{self.identity}",))
            self._reader_connection = conn
            try:
                yield
            finally:
                self._reader_connection = None
                self._known = None
                self._parent_object = None
                self.sealed = None
                self.deleted = False

    @contextmanager
    def read_command(self, *, opening=False):
        if self._reader_connection is None:
            yield
            return
        from .ops.production import activated

        with activated(self._reader_connection, "score") as cur:
            self.cursor = cur
            try:
                if opening:
                    self._check_access(True)
                yield
            finally:
                self.cursor = None

    @contextmanager
    def lease(self, mode):
        """Hold Source SH/EX until transaction exit. No old head or seal is read."""
        if self.run != runtime.run_id():
            raise PublicationError("Runtime changed during a publication")
        shared = mode == "shared"
        if self.current_only and not shared:
            raise PublicationError("A reduced score view cannot publish")
        if shared and self.stream_reads:
            with self._read_stream():
                yield
            return
        with ExitStack() as lease, ExitStack() as batch:
            single = self.bridge and self.viewer_owner and not shared
            owner = (batch if single else lease).enter_context(runtime.session("score"))
            lock = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
            owner.execute(
                "SELECT set_config('lock_timeout',%s,true)",
                (f"{max(1, int(self.store.lock_timeout * 1000))}ms",),
            )
            owner.execute(f"SELECT {lock}(hashtextextended(%s,0))", (f"score/{self.run}/{self.identity}",))
            self.transaction = batch
            if shared:
                owner.execute("SET TRANSACTION READ ONLY")
            self.cursor = (
                batch.enter_context(runtime.session("score"))
                if self.bridge and not shared and not single else owner
            )
            try:
                if self.viewer_owner and not shared:
                    from .ops.account_worker import start_write
                    start_write(self, self.viewer_owner)
                elif self.public_token and not shared:
                    from .public_scores import begin
                    begin(self)
                elif self.proxy_actor and not shared:
                    from .proxy_scores import begin
                    begin(self)
                elif self.merged_owner and not shared:
                    from psycopg2.errors import RaiseException
                    from .merged import begin
                    try:
                        begin(self)
                    except RaiseException as exc:
                        raise PublicationError("Merged publication admission denied") from exc
                elif self.hiroba_actor and not shared:
                    from .hiroba import begin
                    begin(self)
                elif self.wahlap_actor and not shared:
                    from .wahlap import begin
                    begin(self)
                self._check_access(shared)
                yield
            finally:
                self.stages.clear()
                self._known = None
                self._parent_object = None
                self.sealed = None
                self.deleted = False
                self.cursor = self.transaction = None

    def _check_access(self, shared):
        source = slim.source_row(self.cursor, self.identity)
        if source is None:
            self.deleted = False
            return
        extra = source["extra"]
        self.deleted = bool(extra.get("deleted") or extra.get("excluded"))
        if self.deleted and not shared:
            raise PublicationError("Score source was deleted")
        # The old current_only/managed storage qualification is deliberately
        # not consulted here.  Source permission and ownership are enforced by
        # the existing binding/admission layer.

    def require_active_writer(self):
        if self.deleted:
            raise PublicationError("Source cannot be reacquired automatically")

    def current_digest(self, cursor):
        source = slim.source_row(cursor, self.identity)
        if source is None or not source["extra"].get("current_present", False):
            return None
        return source["last_snapshot_key"]

    def check_observation(self, digest):
        if self.current_digest(self.cursor) != digest:
            raise PublicationError("Score changed during acquisition")

    def current_metadata(self):
        # Kept for callers that ask for the legacy sealed projection.  Slim
        # sources have no seal; a missing current is represented by None.
        return None

    def current_document(self):
        document = slim.current_document(self.cursor, self.identity)
        if document is None:
            raise FileNotFoundError("No active current score")
        return document

    def _submission(self, snapshot_key, kinds):
        """Read only the exact runtime head under Source EX, never an archived delta."""
        self.store._require_lock(write=True)
        self.cursor.execute(
            """SELECT (p.payload->'data')::text,p.payload->'origin' FROM da2_slim.score_source s
               JOIN da2_slim.score_snapshot p ON (p.source_id,p.snapshot_key)=(s.id,s.last_snapshot_key)
               WHERE s.id=%s AND s.last_snapshot_key=%s AND p.kind=ANY(%s)
                 AND s.extra->>'current_present'='true'""",
            (self.identity, snapshot_key, kinds),
        )
        row = self.cursor.fetchone()
        if not row:
            return None
        text, origin = row
        if (not origin or origin.get("source") != "runtime" or origin.get("logical_name") != "current"
                or origin.get("current_present") is not True or origin.get("deleted")
                or origin.get("kind") == "delta" or origin.get("full_state") == "delta"):
            return None
        raw = text.encode("utf-8") if text else b""
        if len(raw) != origin.get("content_bytes") or sha256(raw).hexdigest() != origin.get("content_sha256"):
            raise PublicationError("Invalid stored current submission")
        return self._json(raw)

    def native_score_evidence(self, manifest):
        """Attest the exact committed bytes read by the holder of this lease."""
        from .slim.native_evidence import verified_native_hash

        self.store._require_lock()
        current = (manifest or {}).get("files", {}).get("current")
        if not current:
            raise PublicationError("No current score")
        return {
            "revision": current["sha256"],
            "contentSha256": verified_native_hash(self.cursor, self.identity, manifest),
        }

    def full_submission(self, snapshot_key):
        """Only an explicitly complete submission can be used to compare two pulls."""
        return self._submission(snapshot_key, ["full"])

    def projection_matches(self, submitted, live):
        """Recheck the catalog under the same source lease as full_submission."""
        self.store._require_lock(write=True)
        return projection_matches(self.cursor, submitted, live)

    def checkpoint_submission(self, snapshot_key):
        """Manual checkpoints preserve unmarked input without certifying it as complete."""
        return self._submission(snapshot_key, ["full", "unknown"])

    def matches_checkpoint(self, snapshot_key, document):
        from taiko_store.score_delta import same_value

        submitted = self.checkpoint_submission(snapshot_key)
        return submitted is not None and same_value(submitted, document)

    def acknowledge(self):
        if not self.bridge:
            raise PublicationError("Not a pipe lease")
        self.transaction.close()
        self.stages.clear()
        self.cursor = None if self.viewer_owner else self.transaction.enter_context(runtime.session("score"))

    def receipt(self, cid=None):
        if cid is None:
            result = _copy(self._state().manifest)
        else:
            result = slim.receipt(self.cursor, self.identity, cid, current_only=self.current_only)
        if result is not None:
            self.store._validate_manifest(result)
            if cid and self.current_only and result.get("lastSnapshotKey") and "current" in result["files"]:
                self._parent_object = result["files"]["current"]["sha256"], result["lastSnapshotKey"]
        return result

    def names_current(self, cid, digest):
        """Check a superseded live object's recorded name under the same score lease."""
        return slim.names_object(self.cursor, self.identity, cid, digest)

    def stage(self, data):
        digest = sha256(data).hexdigest()
        self.stages.setdefault(digest, data)
        return dict(sha256=digest, bytes=len(data))

    def read_object(self, reference):
        digest = reference["sha256"]
        raw = self.stages.get(digest)
        if raw is None:
            raw = self._read_object(digest)
        if len(raw) != reference["bytes"] or sha256(raw).hexdigest() != digest:
            raise PublicationError("PostgreSQL object mismatch")
        return raw

    def _is_current(self, state, digest):
        return state.raw is not None and state.manifest["files"]["current"]["sha256"] == digest

    def _read_object(self, digest):
        state = self._state()
        if self._is_current(state, digest):
            return state.raw
        key = state.keys.get(digest)
        if self.current_only and self._parent_object and self._parent_object[0] == digest:
            key = self._parent_object[1]
        return slim.read_object(self.cursor, self.identity, digest, key=key)

    def document(self, digest):
        state = self._state()
        if self._is_current(state, digest):
            return _copy(state.document)
        return slim.document_by_digest(self.cursor, self.identity, digest, key=state.keys.get(digest))

    def history_documents(self, references):
        """Read one ordered manifest under its shared lease, in bounded batches."""
        state = self._state()
        start = 0
        while start < len(references):
            end, size = start, 0
            while end < min(len(references), start + 64):
                length = references[end]["bytes"]
                if end > start and size + length > 4 * 1024**2:
                    break
                size += length
                end += 1
            digests = [ref["sha256"] for ref in references[start:end]]
            keys = {}
            for digest in digests:
                if not self._is_current(state, digest):
                    key = state.keys.get(digest)
                    if key is None:
                        raise PublicationError("Missing history snapshot")
                    keys[key] = digest
            documents = {}
            if keys:
                self.cursor.execute(
                    """SELECT snapshot_key, payload->'origin'->>'content_sha256', payload->'data'
                       FROM da2_slim.score_snapshot
                       WHERE source_id=%s AND snapshot_key=ANY(%s)""",
                    (self.identity, list(keys)),
                )
                for key, digest, document in self.cursor:
                    if keys.get(key) != digest:
                        raise PublicationError("History snapshot changed during read")
                    documents[digest] = document
                if len(documents) != len(keys):
                    raise PublicationError("Missing history snapshot")
            for digest in digests:
                if self._is_current(state, digest):
                    yield _copy(state.document)
                else:
                    yield documents[digest]
            start = end

    def activate(self, origin):
        # Source existence is handled by admission.  The new model has no
        # publication baseline, origin or head promotion step.
        return None

    def adopt(self):
        source = slim.source_row(self.cursor, self.identity)
        if source is None:
            slim.ensure_source(self.cursor, self.identity, "real", "unknown")
        current = slim.manifest(self.cursor, self.identity)
        if current:
            return current
        return slim.empty_adoption(self.identity)

    def _bytes(self, reference):
        raw = self.stages.get(reference["sha256"])
        if raw is not None:
            return raw
        return self.read_object(reference)

    @staticmethod
    def _json(raw):
        import json
        from .score import _finite, _unique_object

        try:
            value = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_finite, parse_float=_finite)
            if not isinstance(value, dict):
                raise ValueError("Score must be an object")
            return value
        except (ValueError, RecursionError) as exc:
            raise PublicationError("Invalid score JSON") from exc

    @staticmethod
    def _ns(value):
        return int(round(value * 1e9)) if isinstance(value, (int, float)) else None

    def _enqueue_published(self, commit_id, current):
        aggregate = f"score/{self.run}/{self.identity}"
        operation = str(uuid5(NAMESPACE_URL, aggregate + "/" + commit_id))
        self.cursor.execute(
            "SELECT coalesce(max(sequence),0)+1 FROM score.outbox WHERE aggregate_id=%s", (aggregate,)
        )
        event_seq = self.cursor.fetchone()[0]
        payload = _json({"commitId": commit_id, "schema": 1})
        events.enqueue(self.cursor, "score", operation, aggregate, event_seq,
                       "score.published", 1, commit_id, payload)

    def append(self, manifest, previous):
        try:
            return self._append(manifest, previous)
        except slim.SlimConflict as exc:
            raise PublicationError(str(exc)) from exc

    def _append(self, manifest, previous):
        previous_files = (previous or {}).get("files", {})
        next_files = manifest["files"]
        changes = {key: ref for key, ref in next_files.items() if previous_files.get(key) != ref}
        removed = [key for key in previous_files if key not in next_files]
        current = slim.UNCHANGED
        current_times = {}
        if "current" in changes:
            raw = self._bytes(changes["current"])
            current = self._json(raw)
            current_times = {
                "mtime_ns": self._ns(manifest.get("fileMtimes", {}).get("current")),
                "ctime_ns": self._ns(manifest.get("fileCtimes", {}).get("current")),
            }
        elif "current" in removed:
            current = None
        history = {}
        history_times = {}
        for key, ref in changes.items():
            if key.startswith("history/"):
                history[key] = self._json(self._bytes(ref))
                history_times[key] = {
                    "mtime_ns": self._ns(manifest.get("fileMtimes", {}).get(key)),
                    "ctime_ns": self._ns(manifest.get("fileCtimes", {}).get(key)),
                }
        for key in removed:
            if key.startswith("history/"):
                history[key] = None
        if current is slim.UNCHANGED and not history:
            # Unchanged current/dependency-only publishes no longer produce a
            # synthetic publication-chain receipt.
            dependency = manifest.get("dependencyHash")
            if dependency is not None:
                return slim.set_dependency_hash(self.cursor, self.identity, dependency)
            return slim.manifest(self.cursor, self.identity)
        active_history = [key for key in next_files if key.startswith("history/")]
        commit_id = manifest.get("commitId")
        source = slim.source_row(self.cursor, self.identity)
        writer = None
        account = None
        if isinstance(current, dict):
            meta = current.get("_meta") if isinstance(current.get("_meta"), dict) else {}
            writer, account = meta.get("source"), meta.get("source_account") or meta.get("sourceAccount")
        if source is not None:
            writer = writer or source["extra"].get("writer_source")
            account = account or source["extra"].get("source_account")
        result = slim.write_publication(
            self.cursor, self.identity,
            commit_id=commit_id, sequence=manifest.get("sequence", 0),
            parent=(previous or {}).get("commitId"),
            request_hash=manifest.get("requestHash"),
            current=current, history=history or None, active_history=active_history,
            current_snapshot_key=f"runtime:{commit_id}:current" if current is not slim.UNCHANGED else None,
            history_times=history_times, current_times=current_times,
            dependency_hash=manifest.get("dependencyHash"),
            submitted=changes.get("current"), parent_object=previous_files.get("current", {}).get("sha256"),
            writer_source=writer, source_account=account,
            expected_base=(previous or {}).get("lastSnapshotKey"),
        )
        if current is not slim.UNCHANGED and previous is not None:
            self._enqueue_published(commit_id, current)
        if current is not slim.UNCHANGED:
            score_wakeup.notify(self.cursor, self.run)
        return result if result is not None else slim.manifest(self.cursor, self.identity)


def hiroba_cooldown(source, action, *, seconds=None):
    """Keep admission independent of score rollback, serializing by provider account."""
    with runtime.session("score", readonly=action == "peek") as cur:
        run = runtime.run_id()
        if action != "peek":
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"hiroba/{run}/{source}",))
        if action == "release":
            cur.execute("DELETE FROM score.hiroba_cooldown WHERE source_id=%s", (source,))
            return
        cur.execute("SELECT acquired_epoch FROM score.hiroba_cooldown WHERE source_id=%s", (source,))
        row = cur.fetchone()
        if action == "peek":
            return row[0] if row else None
        if action != "acquire" or not seconds:
            raise ValueError("invalid cooldown request")
        cur.execute("SELECT floor(extract(epoch from clock_timestamp()))::bigint")
        epoch = cur.fetchone()[0]
        if row and row[0] + seconds > epoch:
            return row[0]
        cur.execute(
            """INSERT INTO score.hiroba_cooldown VALUES (%s,%s,%s)
                       ON CONFLICT(run_id,source_id) DO UPDATE SET acquired_epoch=EXCLUDED.acquired_epoch""",
            (run, source, epoch),
        )
