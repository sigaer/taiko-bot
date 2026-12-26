"""Pinned local sessions, read-only unless explicitly activated. A credential cannot select another host, login or database."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from threading import Lock
from weakref import WeakKeyDictionary
import os
from pathlib import Path
from uuid import UUID

SOCKET = "/run/taiko-da2-pg"
PORT = 55432
DATABASE = "taiko_da2"
CLUSTER = "taiko-da2"
# Both the installer and the live lease must require this reviewed schema.
# Agreement between an old runtime and an old history is insufficient.
GROWTH_RUNTIME_VERSION = 11
_lock = Lock()
_pool = None
_identity = None
# A physical connection can serve multiple domains. Never cache a grant or a partition status.
_verified = WeakKeyDictionary()


@lru_cache(maxsize=1)
def _check_socket(path, port):
    root = Path(path)
    if (root.resolve(strict=True) != root or root.stat().st_mode & 0o007
            or not (root / f".s.PGSQL.{port}").is_socket()):
        raise ValueError("invalid local endpoint")


def settings():
    env = os.environ
    if env.get("TAIKO_DA2_MODE") not in ("production", "acceptance") or any(
        name.startswith(("DA2_TEST_", "TAIKO_DB_", "PG")) or name == "TAIKO_ALLOW_TEST_DB_MUTATION"
        for name in env
    ):
        raise ValueError("separate acceptance environment required")
    service = env["TAIKO_DA2_SERVICE"]
    if service not in ("bot", "worker", "sync", "timer"):
        raise ValueError("unrecognized service")
    _check_socket(SOCKET, PORT)
    pin = env.get("TAIKO_DA2_SYSTEM_ID")
    if env["TAIKO_DA2_MODE"] == "production":
        if not pin or not pin.isascii() or not pin.isdecimal() or not 1 <= len(pin) <= 20:
            raise ValueError("production requires pinned system identifier")
    elif pin is not None:
        raise ValueError("production identity in acceptance environment")
    return service, str(UUID(env["TAIKO_DA2_RUN_ID"])), os.getpid(), pin


def target():
    if "TAIKO_DA2_WRITE_TRIAL" in os.environ:
        raise ValueError("retired database target")
    return DATABASE


def pool(*, retain=1):
    """Set the idle count only at first acquisition. The role's ceiling is unchanged."""
    from .access import BUDGET, Pool

    global _pool, _identity
    key = (*settings(),target())
    with _lock:
        if _pool is None:
            service = key[0]
            _pool = Pool(service, BUDGET[service][0], retain=retain, host=SOCKET, port=PORT, dbname=target(),
                         application_name="da2-" + service, passfile="/etc/taiko-da2/no-passfile",
                         options="-c default_transaction_read_only=on -c timezone=UTC")
            _identity = key
        if _identity != key:
            raise RuntimeError("service, PID or business run changed")
        return _pool


_probe = ContextVar("da2_score_trial", default=None)


def internal_writer():
    service, run, _, pin = settings()
    return (pin is not None and os.environ.get("TAIKO_DA2_INTERNAL_RUN") == run
            and os.environ.get("HOST") == "127.0.0.1" and (service in {"bot", "worker", "timer"} or
                (service == "sync" and os.getenv("TAIKO_VIEWER_ACCOUNT_WORKER") == "1"))
            and os.environ.get("TAIKO_COMPUTE_ONLY") is None
            and os.environ.get("TAIKO_DA2_PROBE") is None and target() == DATABASE)


@contextmanager
def acceptance(domain, *, readonly=True):
    cur = _probe.get()
    if cur is not None and domain == "score":
        yield cur
        return
    with _lease(domain, write=not readonly and internal_writer()) as cur:
        yield cur


@contextmanager
def rollback_score():
    """One local sync publication, never commit the transaction or its notifications."""
    if (os.getenv("TAIKO_DA2_PROBE") != "rollback" or settings()[0] != "sync"
            or not settings()[3] or _probe.get() is not None):
        raise RuntimeError("not a local sync trial")

    class Finished(Exception):
        pass

    try:
        with _lease("score", trial=True) as cur:
            token = _probe.set(cur)
            try:
                yield
            finally:
                _probe.reset(token)
            raise Finished
    except Finished:
        pass


@contextmanager
def _lease(domain, *, trial=False, write=False):
    with pool().connection(domain) as conn, activated(conn, domain, trial=trial, write=write) as cur:
        yield cur


@contextmanager
def activated(conn, domain, *, trial=False, write=False):
    """Enter the domain role and verify the live lease in one libpq command."""
    from ..db import transaction_setup

    setup = transaction_setup(conn, domain)
    with conn, conn.cursor() as cur:
        _validate(cur, domain, setup, trial, write)
        yield cur


def validate(cur, domain, *, trial=False, write=False):
    """Validate a cursor on which transaction() has already activated the role."""
    _validate(cur, domain, "", trial, write)


def _validate(cur, domain, setup, trial, write):
    service, run, _, pin = settings()
    if write and not internal_writer():
        raise ValueError("production commits are disabled")
    mode = "READ COMMITTED, READ WRITE" if write else "REPEATABLE READ, " + ("READ WRITE" if trial else "READ ONLY")
    conn = cur.connection
    checked = _verified.setdefault(conn, {})
    identity = (conn.get_backend_pid(), service, run, pin, target())
    fresh = checked.get(domain) != identity
    endpoint = ""
    if fresh:
        endpoint = """,current_database(),current_setting('cluster_name'),
                      current_setting('listen_addresses'),inet_server_addr(),session_user"""
        if pin:
            endpoint += ",da2_endpoint.system_id()"
    grant = ",da2_endpoint.authorized_run()::text" if pin else ""
    schema = f"AND r.schema_version=(SELECT max(version) FROM {domain}.schema_history)" if fresh else ""
    if domain == "growth":
        schema += f" AND r.schema_version={GROWTH_RUNTIME_VERSION}"
    # The score role already sees only verified source partitions through RLS.
    # Live Catalog, Compute, Control, Growth and Portfolio use only 'runtime'.
    # Principal also reads the native bindings and Hiroba vault across partitions.
    # Every run predicate uses the same verified UUID. Independent
    # partition probes avoid planning a correlated join on each lease.
    other = ""
    if domain == "principal" or not pin:
        other = f"AND NOT EXISTS (SELECT FROM {domain}.partition p WHERE p.run_id=%(run)s AND p.status<>'verified')"
    cur.execute(f"""{setup}SET TRANSACTION ISOLATION LEVEL {mode};
        SET LOCAL search_path=pg_catalog,{domain};
        SELECT set_config('taiko.run_id',%(run)s,true);
        SELECT current_user,current_setting('transaction_read_only'){grant}{endpoint}
        FROM {domain}.migration_run r WHERE r.run_id=%(run)s AND r.source_system='runtime'
          AND EXISTS (SELECT FROM {domain}.partition p WHERE p.run_id=%(run)s
                      AND p.partition_key='runtime' AND p.status='verified')
          {schema} {other}""", {"run": run})
    row = cur.fetchone()
    if not row:
        raise ValueError("inactive or partial run")
    expected = (f"da2_{domain}_app", "off" if trial or write else "on")
    if pin:
        expected += (run,)
    if fresh:
        expected += (target(), CLUSTER, "", None, "taiko_" + service)
        if pin:
            expected += (pin,)
    if row != expected:
        raise ValueError("unexpected service identity or business grant")
    if fresh:
        checked[domain] = identity
