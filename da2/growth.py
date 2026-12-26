"""PostgreSQL transactions used by the existing growth and recommendation engines.

The service issues parameterized domain statements. RLS supplies the run and
player namespace, including for lookups by batch ID. Different publications can
reuse IDs in independent rehearsal runs without sharing balances or receipts.
"""
from contextlib import contextmanager
from decimal import Decimal
from functools import lru_cache
import json
import re
from time import monotonic

from psycopg2.errors import LockNotAvailable
from psycopg2.extras import register_default_jsonb

from .db import transaction
from .runtime import dedicated, reading, run_id, session


_NUMERIC = 1700  # pg_type.oid. Sums of integers arrive as Decimal, nothing else does.


class Row(tuple):
    """Business callers use both positional unpacking and dict(row)."""

    def __new__(cls, fields, values, places=None):
        row = super().__new__(cls, values)
        row.fields = fields
        row.places = places or _places(fields)
        return row

    def keys(self):
        return self.fields

    def __getitem__(self, key):
        return super().__getitem__(self.places[key] if isinstance(key, str) else key)


def _places(fields):
    return {name: i for i, name in reversed(tuple(enumerate(fields)))}  # The first of two equal names.


class Result:
    def __init__(self, cursor, *, generated=False):
        self.rowcount = cursor.rowcount
        self.lastrowid = None
        self.rows = iter(())
        if generated:
            if self.rowcount:
                self.lastrowid = cursor.fetchone()[0]
        elif cursor.description:
            # Storage coordinates are not fields on domain records.
            columns = [(i, c.name) for i, c in enumerate(cursor.description)
                       if c.name not in ('run_id', 'scope_key', 'rowid')]
            fields = tuple(name for _, name in columns)
            places = _places(fields)
            keep = [i for i, _ in columns]
            exact = any(cursor.description[i].type_code == _NUMERIC for i in keep)
            # Nested reads must not invalidate an outer iteration.
            rows = cursor.fetchall()
            if not exact and len(keep) == len(cursor.description):
                self.rows = (Row(fields, row, places) for row in rows)
            else:
                self.rows = (Row(fields, [int(r[i]) if exact and isinstance(r[i], Decimal) else r[i]
                                          for i in keep], places) for r in rows)

    def fetchone(self):
        return next(self.rows, None)

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return self.rows


_BATCH_TABLE = re.compile(r'\b(FROM|JOIN|UPDATE|INTO) (batches|events|prepared_pool|publication_head|bot_sheet_delivery)\b')
_EVIDENCE_TABLE = re.compile(r'\b(FROM|INTO) (watch|receipt|chart)\b')
_NAMED = re.compile(r'(?<!:):([a-z_]+)\b')


def _growth_statement(query):
    # Business IDs survive explicit promotion. A ledger writer holds the run
    # lock, so continue after that run's high-water mark even when the global
    # PostgreSQL identity sequence is behind imported values.
    for table in ('reward', 'practice_event', 'activity', 'purchase', 'makina_visit'):
        prefix = f'INSERT INTO {table}('
        if query.startswith(prefix):
            query = query.replace(prefix, prefix + 'id,', 1)
            query = query.replace('VALUES(', f'VALUES((SELECT COALESCE(MAX(id),0)+1 FROM {table}),', 1)
            break
    expressions = {
        "json_each(:actions) a": "jsonb_array_elements_text(:actions::jsonb) WITH ORDINALITY a(value,key)",
        "SELECT value FROM json_each(?)": "SELECT value::bigint FROM jsonb_array_elements_text(?::jsonb)",
        "json_extract(spec,'$.chart')": "(spec::jsonb->>'chart')",
        "json_extract(t.spec,'$.chart')": "(t.spec::jsonb->>'chart')",
        "json_extract(t.spec,'$.action.actionId')": "(t.spec::jsonb #>> '{action,actionId}')",
        "json_extract(detail,'$.previous_observation.sequence')": "(detail::jsonb #>> '{previous_observation,sequence}')::bigint",
    }
    for name in ('binding', 'source', 'rawChart'):
        expressions[f"json_extract(detail,'$.current_observation.{name}')"] = (
            "detail::jsonb #>> '{current_observation," + name + "}'")
    for template, projection in expressions.items():
        query = query.replace(template, projection)
    return query


@lru_cache(maxsize=512)
def _compiled(domain, query, named):
    """The PostgreSQL text of a static SQL template. Parameters are never part of it."""
    if domain == 'growth':
        query = _growth_statement(query)
    query = _NAMED.sub(r'%(\1)s', query) if named else query.replace('?', '%s')
    if domain in ('score', 'portfolio'):
        relations = _BATCH_TABLE if domain == 'portfolio' else _EVIDENCE_TABLE
        query = relations.sub(r'\1 ' + domain + r'.live_\2', query)
        return query.replace("ON CONFLICT(", "ON CONFLICT(run_id,scope_key,"), False
    query = query.replace("ON CONFLICT(", "ON CONFLICT(run_id,")
    generated = query.startswith(('INSERT INTO practice_event(', 'INSERT INTO purchase(', 'INSERT INTO reward('))
    return query + ' RETURNING id' if generated else query, generated


class BusinessTransaction:
    postgres = True

    def __init__(self, cursor, domain):
        self.cursor = cursor
        self.domain = domain
        if domain == 'portfolio':
            register_default_jsonb(cursor, loads=lambda value: value)

    def execute(self, query, params=()):
        query, generated = _compiled(self.domain, query, isinstance(params, dict))
        self.cursor.execute(query, params)
        return Result(self.cursor, generated=generated)

    def executemany(self, query, rows):
        for row in rows:
            self.execute(query, row)


def _lock(cursor, namespace, identity=''):
    key = '/'.join((run_id(), namespace, identity))
    cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (key,))


@contextmanager
def ledger(*, readonly=False, writer=None, before_retry=None):
    if readonly and writer is None:
        # Immutable cards belong to the same snapshot as the goals that name them.
        with reading('growth') as cur:
            yield BusinessTransaction(cur, 'growth')
        return
    # A first visit with a large archive may outlast a bot's 5s lock timeout.
    # Only a failed attempt to enter this specific lock may acquire a new
    # lease. Never replay role setup failures, the caller's work or a commit.
    started = monotonic()
    for attempt in range(3):
        blocked = None
        try:
            with (writer or session)('growth', readonly=readonly) as cur:
                if not readonly:
                    # Target IDs and receipt IDs are assigned across the whole run.
                    try:
                        _lock(cur, 'growth-ledger')
                    except LockNotAvailable as error:
                        blocked = error
                        raise
                yield BusinessTransaction(cur, 'growth')
            return
        except LockNotAvailable as error:
            if error is not blocked or before_retry is None or attempt == 2 or monotonic() - started >= 12:
                raise
            # The failed transaction and pool lease have exited before any
            # binding, source or run is checked again.
            before_retry()


@contextmanager
def portfolio(player, *, readonly=False):
    with session('portfolio', readonly=readonly) as cur:
        cur.execute("SELECT set_config('taiko.scope_key', %s, true)", (player,))
        if not readonly:
            _lock(cur, 'portfolio', player)
        yield BusinessTransaction(cur, 'portfolio')


@contextmanager
def build_slot(player):
    # Computation runs outside the batch write transaction. Recheck the head
    # under the normal writer lock before saving the completed candidate pool.
    with session('portfolio') as cur:
        _lock(cur, 'portfolio-build', player)
        yield


def enrolled():
    with session('portfolio', readonly=True) as cur:
        cur.execute('SELECT scope_key FROM portfolio.enrolled_scopes ORDER BY scope_key')
        return [row[0] for row in cur]


def exists(player):
    with portfolio(player, readonly=True) as db:
        return db.execute('SELECT 1 FROM batches LIMIT 1').fetchone() is not None


def save_cards(player, batch, receipts):
    from taiko_bot.portfolio.acceptance import digest
    inserted = 0
    with session('growth') as cur:
        for action, data, checksum in receipts:
            cur.execute('INSERT INTO growth.display_receipt(player,batch,action,payload,checksum) '
                        'VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING payload,checksum',
                        (player, batch, action, data, checksum))
            if cur.rowcount:
                inserted += 1
            else:
                cur.execute('SELECT payload,checksum FROM growth.display_receipt '
                            'WHERE player=%s AND batch=%s AND action=%s', (player, batch, action))
            stored = cur.fetchone()
            if (not stored or stored[1] != checksum or digest([digest(player), stored[0]]) != checksum
                    or digest(json.loads(data)) != digest(stored[0])):
                raise ValueError('conflicting immutable display receipt')
    return inserted


def read_cards(player, pairs):
    if not pairs:
        return {}
    batches, actions = zip(*pairs)
    with session('growth', readonly=True) as cur:
        cur.execute('SELECT r.batch,r.action,r.payload,r.checksum FROM growth.display_receipt r '
                    'JOIN unnest(%s::text[],%s::text[]) AS k(batch,action) USING(batch,action) '
                    'WHERE r.player=%s', (list(batches), list(actions), player))
        return {(batch, action): (payload, checksum) for batch, action, payload, checksum in cur}


def write_proof(player, commit, payload):
    from taiko_bot.portfolio.acceptance import digest
    with session('score') as cur:
        cur.execute('INSERT INTO score.hiroba_receipt(player,commit_id,payload) '
                    'VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING payload', (player, commit, payload.decode()))
        inserted = cur.rowcount
        if not inserted:
            cur.execute('SELECT payload FROM score.hiroba_receipt WHERE player=%s AND commit_id=%s',
                        (player, commit))
        stored = cur.fetchone()
        if not stored or digest(stored[0]) != digest(json.loads(payload)):
            raise ValueError('conflicting immutable Hiroba receipt')
        return inserted


def read_proof(player, commit):
    with session('score', readonly=True) as cur:
        cur.execute('SELECT payload FROM score.hiroba_receipt WHERE player=%s AND commit_id=%s',
                    (player, commit))
        row = cur.fetchone()
        return row[0] if row else None


def same_score_object(player, commit, *digests):
    """A publication is renamed when it is superseded. Accept only names recorded for this commit."""
    from .slim.repository import names_object
    with session('score', readonly=True) as cur:
        return all(names_object(cur, player, commit, digest) for digest in digests)


@contextmanager
def practice(store, *, checkpoint=False, write=False):
    # Checkpoints share the source's EX transaction. Enrollment is allowed under
    # a SH lease and therefore uses a separate short, idempotent transaction.
    if checkpoint:
        cursor = store.repository.cursor
        cursor.execute("SELECT set_config('taiko.scope_key', %s, true)", (store.identity,))
        yield BusinessTransaction(cursor, 'score')
    else:
        with session('score', readonly=not write) as cursor:
            cursor.execute("SELECT set_config('taiko.scope_key', %s, true)", (store.identity,))
            yield BusinessTransaction(cursor, 'score')


def evidence_version(player):
    with session('score', readonly=True) as cur:
        cur.execute("SELECT set_config('taiko.scope_key', %s, true)", (player,))
        cur.execute("""SELECT (SELECT count(*) FROM score.live_chart),
                              (SELECT count(*) FROM score.live_receipt),
                              (SELECT count(*) FROM score.hiroba_receipt WHERE player=%s)""", (player,))
        return cur.fetchone()


def _release_calculation_slot(conn):
    # This dedicated session is used exclusively for the priority and worker
    # keys. Even a cancelled acquisition can own just one of them. Release
    # synchronously before returning the session, including on a direct socket
    # where closing the client does not wait for the backend to exit.
    with transaction(conn, 'portfolio') as cur:
        cur.execute('SELECT pg_advisory_unlock_all()')


@contextmanager
def calculation_slot(interactive, retry):
    """Keep priority while waiting for a worker, with no transaction during CPU work."""
    import time

    priority = run_id() + '/portfolio-priority'
    worker = run_id() + '/portfolio-worker'
    with dedicated('portfolio') as conn:
        try:
            if interactive:
                with transaction(conn, 'portfolio') as cur:
                    cur.execute('SELECT pg_advisory_lock_shared(hashtextextended(%s,0))', (priority,))
                    cur.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))', (worker,))
            else:
                while True:
                    with transaction(conn, 'portfolio') as cur:
                        cur.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))', (priority,))
                        cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0))', (worker,))
                        acquired, = cur.fetchone()
                        cur.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (priority,))
                    if acquired:
                        break
                    time.sleep(retry)
            yield
        except BaseException as error:
            try:
                _release_calculation_slot(conn)
            except Exception as cleanup:
                # DISCARD ALL (or socket teardown) is the final backstop.
                error.add_note(f"Calculation lock cleanup failed: {type(cleanup).__name__}")
            raise
        else:
            _release_calculation_slot(conn)
