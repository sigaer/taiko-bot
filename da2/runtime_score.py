"""The PublicationStore adapter for one PostgreSQL-owned source.

Only raw transport and integrity checks access the byte archive. Ordinary score
reads reconstruct structured rows. The source lease and PG commit serialize
concurrent writers, including independent sync workers.
"""

from collections import defaultdict
from contextlib import ExitStack, contextmanager
from datetime import datetime
from hashlib import sha256
from time import time_ns
from uuid import NAMESPACE_URL, uuid4, uuid5

from psycopg2.extras import execute_values

from taiko_bot.history_adapter import snapshot_name_time
from taiko_store.publication import PublicationError, _json

from . import events, runtime, score_wakeup
from .score import COLUMNS, _SHANGHAI, _decode
from .score_repo import ScoreRepository


def _require_live_run(cursor, run, source):
    # A mixed run cannot adopt absent IDs. Only explicitly managed origins
    # with a verified head can mutate while any current-only evidence exists.
    cursor.execute("""SELECT EXISTS (SELECT FROM score.current_seal WHERE run_id=%s)
                     AND NOT EXISTS (SELECT FROM score.source s JOIN score.head h
                       USING(run_id,partition_key,source_id)
                       WHERE s.run_id=%s AND s.source_id=%s AND s.kind='managed')""",
                   (run,run,source))
    if cursor.fetchone()[0]:
        raise PublicationError("Source lacks an accepted publication history")


def locked_song_keys(user_id):
    with runtime.session("score", readonly=True) as cursor:
        cursor.execute(
            "SELECT song_no, level FROM score.web_song_locks WHERE taiko_id=%s AND is_locked=1",
            (str(user_id),),
        )
        return set(cursor.fetchall())


def insert_rows(cursor, table, prefix, rows):
    # Application roles are subject to RLS. COPY FROM belongs to the offline loader.
    execute_values(cursor, f"INSERT INTO {table} VALUES %s", ((*prefix, *row) for row in rows))


class PostgresScoreRepository:
    def __init__(self, store):
        self.store = store
        self.run = runtime.run_id()
        if not self.run:
            raise PublicationError("PostgreSQL run is required")
        self.identity = store.identity
        self.key = "score/" + sha256(self.identity.encode()).hexdigest()
        self.scope = (self.run, self.key, self.identity)
        self.cursor = None
        self.stages = {}
        self.bridge = False
        self.stream_reads = False
        self._reader_connection = None
        self.wahlap_actor = None
        self.viewer_owner = None
        self.proxy_actor = None
        self.public_token = None
        self.hiroba_actor = None
        self.merged_owner = None
        self.sealed = None
        self.deleted = False

    @contextmanager
    def _read_stream(self):
        """Keep the shared source lock, without holding a snapshot across pipe waits."""
        from .db import transaction

        # The pool always runs DISCARD ALL on return, including EOF and timeout.
        # Take the session lock before opening the first repeatable-read snapshot.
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
                self.sealed = None
                self.deleted = False

    @contextmanager
    def read_command(self, *, opening=False):
        if self._reader_connection is None:
            yield
            return
        from .db import transaction
        from .ops.production import validate

        with transaction(self._reader_connection, "score") as cur:
            validate(cur, "score")
            self.cursor = cur
            try:
                if opening:
                    self._check_access(True)
                yield
            finally:
                self.cursor = None

    @contextmanager
    def lease(self, mode):
        """Hold Source SH/EX until transaction exit. A pipe can commit several commands under EX."""
        if self.run != runtime.run_id():
            raise PublicationError("Runtime changed during a publication")
        shared = mode == "shared"
        if shared and self.stream_reads:
            with self._read_stream():
                yield
            return
        # Acquire the lock before observing a head. A REPEATABLE READ
        # snapshot taken before a blocking SH lock can return a stale head.
        # The Viewer performs exactly one atomic publication. Its proof, locks
        # and score must commit together, with no second idle lock transaction.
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
                batch.enter_context(runtime.session("score")) if self.bridge and not shared and not single else owner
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
                    from .merged import begin
                    begin(self)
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
                self.sealed = None
                self.deleted = False
                self.cursor = self.transaction = None

    def _check_access(self, shared):
        # A current-only run omits excluded sources by design. Do not let an
        # uploader create those missing IDs as if they were new accounts.
        if not shared:
            _require_live_run(self.cursor, self.run, self.identity)
        self.cursor.execute(
            """SELECT s.kind,seal.revision,seal.digest,
                    NOT s.current_present AND EXISTS (
                       SELECT 1 FROM score.tombstone t WHERE (t.run_id,t.partition_key,t.source_id) =
                        (s.run_id,s.partition_key,s.source_id) AND t.logical_name='current')
                FROM score.source s LEFT JOIN score.current_seal seal USING(run_id,partition_key,source_id)
                WHERE (s.run_id,s.partition_key,s.source_id)=(%s,%s,%s)""",
            self.scope,
        )
        row = self.cursor.fetchone()
        if not row:
            return
        kind, revision, digest, self.deleted = row
        if kind == "current_only":
            if not shared:
                raise PublicationError("Current-only source is read-only")
            self.sealed = self.current_metadata()
            if not self.sealed or self.sealed["sha256"] != digest or self.sealed["revision"] != revision:
                raise PublicationError("Invalid current score seal")
            self.sealed.pop("revision")
        elif kind != "managed" or digest is not None:
            raise PublicationError("Unrecognized score source")

    def require_active_writer(self):
        if self.deleted or self.sealed is not None:
            raise PublicationError("Source cannot be reacquired automatically")

    def current_digest(self, cursor):
        doc = ScoreRepository.current_documents(cursor, self.run, [self.identity]).get(self.identity)
        return doc.digest if doc else None

    def check_observation(self, digest):
        if self.current_digest(self.cursor) != digest:
            raise PublicationError("Score changed during acquisition")

    def current_metadata(self):
        ref = ScoreRepository.current_reference(self.cursor, *self.scope)
        if not ref:
            return None
        _, revision, digest, mtime, ctime = ref
        self.cursor.execute("SELECT score.object_size(%s,%s,%s,%s)", (*self.scope, digest))
        size = self.cursor.fetchone()[0]
        if type(size) is not int or not 0 <= size <= self.store.max_file_bytes:
            raise PublicationError("Invalid current object size")
        return dict(revision=revision, sha256=digest, bytes=size, mtime=mtime / 1e9, ctime=ctime / 1e9)

    def current_document(self):
        doc = ScoreRepository.current_documents(self.cursor, self.run, [self.identity]).get(self.identity)
        if not doc:
            raise FileNotFoundError("No active current score")
        return ScoreRepository.load_current(self.cursor, doc)

    def acknowledge(self):
        """Never acknowledge publication to another process before durable commit."""
        if not self.bridge:
            raise PublicationError("Not a pipe lease")
        self.transaction.close()
        self.stages.clear()
        # Viewer batches publish once. Opening another transaction after COMMIT
        # can lose the acknowledgement if the connection pool is unavailable.
        self.cursor = None if self.viewer_owner else self.transaction.enter_context(runtime.session("score"))

    def receipt(self, cid=None):
        if cid is None:
            self.cursor.execute(
                "SELECT commit_id FROM score.head WHERE (run_id,partition_key,source_id)=(%s,%s,%s)",
                self.scope,
            )
            row = self.cursor.fetchone()
            if not row:
                return None
            cid = row[0]
        self.cursor.execute(
            """SELECT sequence,parent_id,request_digest,dependency_digest
            FROM score.business_revision WHERE (run_id,partition_key,source_id,commit_id)=(%s,%s,%s,%s)""",
            (*self.scope, cid),
        )
        row = self.cursor.fetchone()
        if not row:
            raise FileNotFoundError("Publication receipt missing")
        seq, parent, request, dependency = row
        result = dict(
            schema=1,
            identity=self.identity,
            commitId=cid,
            sequence=seq,
            files={},
            fileMtimes={},
            fileCtimes={},
        )
        for key, value in (
            ("previousCommitId", parent),
            ("requestHash", request),
            ("dependencyHash", dependency),
        ):
            if value is not None:
                result[key] = value
        self.cursor.execute(
            """SELECT logical_name,digest,mtime_ns,ctime_ns,score.object_size(run_id,partition_key,source_id,digest)
            FROM score.observation WHERE (run_id,partition_key,source_id,revision)=(%s,%s,%s,%s) ORDER BY ordinal""",
            (*self.scope, cid),
        )
        for key, digest, mt, ct, size in self.cursor:
            result["files"][key] = dict(sha256=digest, bytes=size)
            result["fileMtimes"][key] = mt / 1e9
            result["fileCtimes"][key] = ct / 1e9
        self.store._validate_manifest(result)
        return result

    def stage(self, data):
        digest = sha256(data).hexdigest()
        self.stages.setdefault(digest, data)
        return dict(sha256=digest, bytes=len(data))

    def read_object(self, reference):
        digest = reference["sha256"]
        raw = self.stages.get(digest)
        if raw is None:
            self.cursor.execute("SELECT score.read_object(%s,%s,%s,%s)", (*self.scope, digest))
            row = self.cursor.fetchone()
            if not row or row[0] is None:
                raise PublicationError("Missing PostgreSQL object")
            raw = bytes(row[0])
        if len(raw) != reference["bytes"] or sha256(raw).hexdigest() != digest:
            raise PublicationError("PostgreSQL object mismatch")
        return raw

    def document(self, digest):
        return ScoreRepository.document(self.cursor, *self.scope, digest)

    def activate(self, origin):
        """Initialize a PG journal only after the channel has authorized this origin."""
        if origin == "managed":
            return
        if origin == "new":
            self.adopt()
            return
        if origin != "current_only" or not self.sealed:
            raise PublicationError("Missing authorized score baseline")
        baseline, self.sealed = self.sealed, None
        self.append(dict(
            schema=1, identity=self.identity, sequence=0, commitId=uuid4().hex,
            files={"current": {k: baseline[k] for k in ("sha256", "bytes")}},
            fileMtimes={"current": baseline["mtime"]}, fileCtimes={"current": baseline["ctime"]},
        ), None)

    def adopt(self):
        # A brand-new source has an empty genesis, never an implicit import from the old tree.
        runtime.ensure_partition(self.cursor, "score", self.key)
        self.cursor.execute("INSERT INTO score.source VALUES (%s,%s,%s,'managed',false)", self.scope)
        value = dict(
            schema=1,
            identity=self.identity,
            sequence=0,
            commitId=uuid4().hex,
            files={},
            fileMtimes={},
            fileCtimes={},
        )
        return self.append(value, None)

    def _raw(self, digest, data):
        self.cursor.execute(
            "INSERT INTO score.raw_record VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (*self.scope, digest, len(data), data),
        )

    def _project(self, digest, ref):
        raw = self.read_object(ref)
        rows = defaultdict(list)
        gaps = set()
        meta = _decode(raw, (self.identity, digest), rows, gaps)
        if any(kind not in ("nonstandard_counter", "nonstandard_songs") for kind, _, _ in gaps):
            raise PublicationError("Invalid live score input")
        self._raw(digest, raw)
        stamp = time_ns()
        self.cursor.execute(
            "INSERT INTO score.material VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (*self.scope, "objects/" + digest, digest, stamp, stamp),
        )
        # Resolve the immutable document once. The old insertable views repeat
        # the same key lookup for each chart and extension field.
        self.cursor.execute("""SELECT document_id FROM score.document_key
            WHERE (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s)""", (*self.scope, digest))
        document_id, = self.cursor.fetchone()
        for table in ("chart_score", "field_value"):
            columns = ",".join(COLUMNS[table][2:])
            execute_values(self.cursor, f"INSERT INTO score.{table}_compact(document_id,{columns}) VALUES %s",
                           ((document_id, *row[2:]) for row in rows[table]), page_size=500)
        insert_rows(self.cursor, "score.merge_input", self.scope[:2], rows["merge_input"])
        return meta

    def _observe(self, manifest):
        self.cursor.execute(
            """SELECT DISTINCT ON(digest) digest,full_state,writer_source,source_account,observed_at
             FROM score.observation WHERE (run_id,partition_key,source_id)=(%s,%s,%s)""",
            self.scope,
        )
        decoded = {r[0]: r[1:] for r in self.cursor}
        entries = []
        keys = manifest["files"]

        def ns(field, key):
            return round(manifest[field][key] * 1e9)

        def history_order(key):
            stamp = snapshot_name_time(key) or datetime.fromtimestamp(
                manifest["fileMtimes"][key], _SHANGHAI
            ).replace(tzinfo=None)
            return stamp, key

        order = sorted((k for k in keys if k != "current"), key=history_order)
        if "current" in keys:
            order.insert(0, "current")
        for ordinal, name in enumerate(order, 0 if "current" in keys else 1):
            ref = keys[name]
            digest = ref["sha256"]
            if digest not in decoded:
                decoded[digest] = self._project(digest, ref)
            state, writer, account, observed = decoded[digest]
            basis = "current" if ordinal == 0 else "filename" if snapshot_name_time(name) else "mtime"
            entries.append(
                (
                    manifest["commitId"],
                    ordinal,
                    name,
                    digest,
                    ns("fileMtimes", name),
                    ns("fileCtimes", name),
                    state,
                    writer,
                    account,
                    basis,
                    observed,
                )
            )
        insert_rows(self.cursor, "score.observation", self.scope, entries)

    def append(self, manifest, previous):
        if "current" in manifest["files"]:
            self.require_active_writer()
        cid = manifest["commitId"]
        # The native journal starts at zero; old growth/recommendation cursors
        # retain their pre-cutover numbering in the business projection.
        local_sequence = 0
        if previous:
            self.cursor.execute("""SELECT sequence FROM score.head WHERE
                (run_id,partition_key,source_id,commit_id)=(%s,%s,%s,%s)""",
                (*self.scope, previous["commitId"]))
            prior = self.cursor.fetchone()
            if not prior or previous["sequence"] + 1 != manifest["sequence"]:
                raise PublicationError("Source advanced during score update")
            local_sequence = prior[0] + 1
        data = _json(manifest)
        digest = sha256(data).hexdigest()
        self._raw(digest, data)
        self.cursor.execute(
            """INSERT INTO score.commit_record VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                *self.scope,
                cid,
                local_sequence,
                manifest.get("previousCommitId"),
                "known" if previous else "origin",
                digest,
                manifest.get("requestHash"),
                manifest.get("dependencyHash"),
            ),
        )
        stamp = time_ns()
        self.cursor.execute(
            "INSERT INTO score.material VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (*self.scope, "commits/" + cid + ".json", digest, stamp, stamp),
        )
        self._observe(manifest)
        if previous:
            removed = previous["files"].keys() - manifest["files"].keys()
            insert_rows(self.cursor, "score.tombstone", self.scope, [(cid, k) for k in sorted(removed)])
        self.store.fault("objects-staged")
        self.cursor.execute(
            """INSERT INTO score.head VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT(run_id,partition_key,source_id) DO UPDATE
            SET commit_id=EXCLUDED.commit_id,sequence=EXCLUDED.sequence""",
            (*self.scope, cid, local_sequence),
        )
        self.cursor.execute(
            """UPDATE score.source SET current_present=%s
            WHERE (run_id,partition_key,source_id)=(%s,%s,%s)""",
            ("current" in manifest["files"], *self.scope),
        )
        if previous and "current" in removed:
            self.deleted = True
        if previous:
            aggregate = f"score/{self.run}/{self.identity}"
            op = str(uuid5(NAMESPACE_URL, aggregate + "/" + cid))
            # Promoted commits are archival, not unprocessed side effects.
            self.cursor.execute(
                "SELECT coalesce(max(sequence),0)+1 FROM score.outbox WHERE aggregate_id=%s", (aggregate,)
            )
            event_seq = self.cursor.fetchone()[0]
            events.enqueue(self.cursor, "score", op, aggregate, event_seq, "score.published", 1, cid, data)
        score_wakeup.notify(self.cursor, self.run)
        return manifest


def hiroba_cooldown(source, action, *, seconds=None):
    """Keep admission independent of score rollback, serializing by provider account."""
    with runtime.session("score", readonly=action == "peek") as cur:
        run = runtime.run_id()
        if action != "peek":
            # Rate limiting precedes the first publication. Only the score
            # writer may admit a new card or promote a verified baseline.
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
