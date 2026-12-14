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

from . import events, runtime
from .score import _SHANGHAI, _decode
from .score_repo import ScoreRepository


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

    @contextmanager
    def lease(self, mode):
        """Hold Source SH/EX until transaction exit. A pipe can commit several commands under EX."""
        if self.run != runtime.run_id():
            raise PublicationError("Runtime changed during a publication")
        shared = mode == "shared"
        # Acquire the lock before observing a head. A REPEATABLE READ
        # snapshot taken before a blocking SH lock can return a stale head.
        with runtime.session("score") as owner, ExitStack() as batch:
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
                batch.enter_context(runtime.session("score")) if self.bridge and not shared else owner
            )
            try:
                yield
            finally:
                self.stages.clear()
                self.cursor = self.transaction = None

    def acknowledge(self):
        """Never acknowledge publication to another process before durable commit."""
        if not self.bridge:
            raise PublicationError("Not a pipe lease")
        self.transaction.close()
        self.stages.clear()
        self.cursor = self.transaction.enter_context(runtime.session("score"))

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
            FROM score.commit_record WHERE (run_id,partition_key,source_id,commit_id)=(%s,%s,%s,%s)""",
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
        for table in ("chart_score", "field_value", "merge_input"):
            insert_rows(self.cursor, "score." + table, self.scope[:2], rows[table])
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
        cid = manifest["commitId"]
        data = _json(manifest)
        digest = sha256(data).hexdigest()
        self._raw(digest, data)
        self.cursor.execute(
            """INSERT INTO score.commit_record VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                *self.scope,
                cid,
                manifest["sequence"],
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
            (*self.scope, cid, manifest["sequence"]),
        )
        self.cursor.execute(
            """UPDATE score.source SET current_present=%s
            WHERE (run_id,partition_key,source_id)=(%s,%s,%s)""",
            ("current" in manifest["files"], *self.scope),
        )
        if previous:
            aggregate = f"score/{self.run}/{self.identity}"
            op = str(uuid5(NAMESPACE_URL, aggregate + "/" + cid))
            # Promoted commits are archival, not unprocessed side effects.
            self.cursor.execute(
                "SELECT coalesce(max(sequence),0)+1 FROM score.outbox WHERE aggregate_id=%s", (aggregate,)
            )
            event_seq = self.cursor.fetchone()[0]
            events.enqueue(self.cursor, "score", op, aggregate, event_seq, "score.published", 1, cid, data)
        return manifest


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
