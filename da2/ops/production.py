"""Pinned local sessions, read-only unless explicitly activated. A credential cannot select another host, login or database."""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
import os
from pathlib import Path
from uuid import UUID

SOCKET = "/run/taiko-da2-pg"
PORT = 55432
DATABASE = "taiko_da2"
CLUSTER = "taiko-da2"
_lock = Lock()
_pool = None
_identity = None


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
    root = Path(SOCKET)
    if (root.resolve(strict=True) != root or root.stat().st_mode & 0o007
            or not (root / f".s.PGSQL.{PORT}").is_socket()):
        raise ValueError("invalid local endpoint")
    pin = env.get("TAIKO_DA2_SYSTEM_ID")
    if env["TAIKO_DA2_MODE"] == "production":
        if not pin or not pin.isascii() or not pin.isdecimal() or not 1 <= len(pin) <= 20:
            raise ValueError("production requires pinned system identifier")
    elif pin is not None:
        raise ValueError("production identity in acceptance environment")
    return service, str(UUID(env["TAIKO_DA2_RUN_ID"])), os.getpid(), pin


def target():
    if "TAIKO_DA2_WRITE_TRIAL" not in os.environ:
        return DATABASE
    if os.environ["TAIKO_DA2_WRITE_TRIAL"]=="wave5":
        if (os.environ.get("TAIKO_DA2_RUN_ID")!="b19487b5-992e-466c-8851-c7fab839db21"
                or os.environ.get("TAIKO_DA2_MODE")!="production"
                or os.environ.get("HOST")!="127.0.0.1"):
            raise ValueError("invalid service trial")
        return "taiko_da2_wave5"
    if (os.environ["TAIKO_DA2_WRITE_TRIAL"] != "wave4" or os.environ.get("TAIKO_DA2_MODE") != "production"
            or os.environ.get("TAIKO_DA2_RUN_ID") != "e417d258-bd3e-47da-8b61-2bb15e43e03b"):
        raise ValueError("invalid isolated write target")
    return "taiko_da2_wave4"


def pool():
    from .access import BUDGET, Pool

    global _pool, _identity
    key = (*settings(),target())
    with _lock:
        if _pool is None:
            service = key[0]
            _pool = Pool(service, BUDGET[service][0], host=SOCKET, port=PORT, dbname=target(),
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
    with _lease(domain, write=not readonly and (target() != DATABASE or internal_writer())) as cur:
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
    with pool().lease(domain) as cur:
        validate(cur, domain, trial=trial, write=write)
        yield cur


def validate(cur, domain, *, trial=False, write=False):
    service, run, _, pin = settings()
    if write and target() == DATABASE and not internal_writer():
        raise ValueError("production commits are disabled")
    if write:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE")
    else:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, " + ("READ WRITE" if trial else "READ ONLY"))
    cur.execute("""SELECT current_database(),current_setting('cluster_name'),
                current_setting('listen_addresses'),inet_server_addr(),session_user,
                current_setting('transaction_read_only'),current_user""")
    if cur.fetchone() != (target(), CLUSTER, "", None, "taiko_" + service, "off" if trial or write else "on", f"da2_{domain}_app"):
        raise ValueError("unexpected acceptance target")
    if pin is not None:
        cur.execute("SELECT da2_endpoint.system_id(),da2_endpoint.authorized_run()::text")
        if cur.fetchone() != (pin,run):
            raise ValueError("production system identifier mismatch")
    cur.execute(f"SET LOCAL search_path=pg_catalog,{domain}")
    cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
    cur.execute(f"""SELECT 1 FROM {domain}.migration_run
                WHERE run_id=%s AND source_system='runtime'
                AND schema_version=(SELECT max(version) FROM {domain}.schema_history)
                AND EXISTS (SELECT 1 FROM {domain}.partition WHERE run_id=%s AND partition_key='runtime')
                AND NOT EXISTS (SELECT 1 FROM {domain}.partition WHERE run_id=%s AND status<>'verified')""",
                (run, run, run))
    if cur.fetchone() is None:
        raise ValueError("inactive or partial run")
