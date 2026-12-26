"""Explicit PostgreSQL composition for the isolated business application."""

from contextlib import contextmanager
from contextvars import ContextVar
import os
from uuid import UUID


def run_id():
    raw = os.getenv("TAIKO_DA2_RUN_ID")
    if "TAIKO_DA2_MODE" in os.environ and (not raw or os.environ["TAIKO_DA2_MODE"] not in ("acceptance", "production")):
        raise RuntimeError("invalid DA2 environment")
    return None if raw is None else str(UUID(raw))


def activate(conn, domain, run_id, *, rules=None):
    """Provision a dedicated application run, never promote imported partitions implicitly."""
    from .db import transaction

    run_id = str(UUID(str(run_id)))
    with transaction(conn, domain, "loader") as cur:
        cur.execute(
            f"""INSERT INTO {domain}.migration_run(run_id,source_system,source_snapshot,mapping_version,schema_version)
            SELECT %s,'runtime',%s,'business-1',max(version) FROM {domain}.schema_history
            ON CONFLICT(run_id) DO NOTHING""",
            (run_id, run_id),
        )
        cur.execute(f"SELECT source_system FROM {domain}.migration_run WHERE run_id=%s", (run_id,))
        if cur.fetchone() != ("runtime",):
            raise ValueError("implicit promotion of a migration run is forbidden")
        _partition(cur, domain, run_id, "runtime")
    if domain == "growth" and rules is not None:
        from .growth_rules import seed

        seed(conn, run_id, rules)


def _partition(cur, domain, run, key):
    from .db import check_domain

    check_domain(domain)
    cur.execute(
        f"""INSERT INTO {domain}.partition
        (run_id,partition_key,expected_count,expected_hash,actual_hash,status)
        VALUES (%s,%s,0,'runtime','runtime','verified') ON CONFLICT DO NOTHING""",
        (run, key),
    )
    cur.execute(f"SELECT status FROM {domain}.partition WHERE run_id=%s AND partition_key=%s", (run, key))
    if cur.fetchone() != ("verified",):
        raise ValueError("inactive partition")


def ensure_partition(cur, domain, key):
    _partition(cur, domain, run_id(), key)


# Read-only snapshots open in this task, by domain. Never a writer, never kept past its own with block.
_reads = ContextVar("da2_reads", default={})


@contextmanager
def reading(domain):
    """Answer the related reads inside this block from one read-only snapshot and one connection."""
    with session(domain, readonly=True) as cur:
        token = _reads.set({**_reads.get(), domain: cur})
        try:
            yield cur
        finally:
            _reads.reset(token)


@contextmanager
def current():
    """An authorization fence must see what is committed now, even if a caller holds an older snapshot."""
    token = _reads.set({})
    try:
        yield
    finally:
        _reads.reset(token)


@contextmanager
def session(domain, *, readonly=False):
    from .db import laboratory, transaction

    if readonly and (shared := _reads.get().get(domain)) is not None:
        yield shared
        return
    run = run_id()
    if not run:
        raise RuntimeError("missing PostgreSQL business run")
    if os.getenv("TAIKO_DA2_MODE") in ("acceptance", "production"):
        from .ops.production import acceptance

        with acceptance(domain, readonly=readonly) as cur:
            yield cur
        return
    with laboratory() as conn, transaction(conn, domain) as cur:
        if readonly:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(f"SET LOCAL search_path=pg_catalog,{domain}")
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
        cur.execute(
            f"""SELECT 1 FROM {domain}.migration_run WHERE run_id=%s AND source_system='runtime'""", (run,)
        )
        if cur.fetchone() is None:
            raise ValueError("inactive PostgreSQL business run")
        yield cur


@contextmanager
def dedicated(domain):
    """Reserve a validated pool slot for a listener or session advisory lock."""
    if "TAIKO_DA2_MODE" not in os.environ:
        from .db import laboratory
        with laboratory() as conn:
            yield conn
        return
    from .ops.production import activated, pool
    with pool().connection(domain) as conn:
        # End the validation snapshot before handing out this dedicated connection.
        with activated(conn, domain):
            pass
        yield conn
