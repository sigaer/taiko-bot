"""PG16 login boundaries. No owner, loader, contracts or archive access from service accounts."""

from contextlib import contextmanager
import os
from pathlib import Path
import stat
from threading import BoundedSemaphore
from psycopg2 import sql
from psycopg2.pool import ThreadedConnectionPool

# Sum across replicas, not per process. One Viewer process currently uses eight pools of four.
BUDGET = {
    "bot": (16, ("score", "principal", "growth", "catalog", "portfolio", "compute", "control")),
    "viewer": (32, ("identity", "product", "annual", "catalog", "community", "ugc", "admin", "control")),
    "worker": (12, ("compute", "catalog", "portfolio", "growth", "score")),
    "sync": (8, ("principal", "score", "control", "catalog")),
    "timer": (4, ("control", "growth", "score", "portfolio")),
}
RESERVE = 20


def credential(service):
    if service not in BUDGET:
        raise ValueError("unknown login")
    root = Path(os.environ["CREDENTIALS_DIRECTORY"])
    if root.resolve(strict=True) != root or root.stat().st_mode & 0o077:
        raise ValueError("private credential directory required")
    with open(
        root / ("da2-" + service),
        "rb",
        opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK),
    ) as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o077
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or info.st_size > 4096
        ):
            raise ValueError("unsafe credential")
        token = f.read(4097).removesuffix(b"\n")
    if not 32 <= len(token) <= 4096 or any(c < 33 or c > 126 for c in token):
        raise ValueError("invalid credential")
    return token.decode("ascii")


def plan(max_connections, reserved):
    total = sum(n for n, _ in BUDGET.values())
    if total + reserved + RESERVE > max_connections:
        raise ValueError("pool budget exceeds safe capacity")
    return dict(allocated=total, headroom=max_connections - reserved - total)


def grant_loader_temp(cur, db):
    # Engine.copy_rows stages RLS-protected COPY in a transaction-local temporary table.
    from da2.db import DOMAINS

    for domain in DOMAINS:
        cur.execute(sql.SQL("GRANT TEMPORARY ON DATABASE {} TO {}").format(
            db, sql.Identifier(f"da2_{domain}_loader")))


def provision(conn):
    """Explicit initial provisioning on a new dedicated database. Fail on any pre-existing login."""
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT current_database(),current_setting('max_connections')::int,
          current_setting('superuser_reserved_connections')::int + current_setting('reserved_connections')::int""")
        name, maximum, reserved = cur.fetchone()
        budget = plan(maximum, reserved)
        db = sql.Identifier(name)
        cur.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(db))
        grant_loader_temp(cur, db)
        for domain in sorted({d for _, domains in BUDGET.values() for d in domains}):
            cur.execute(sql.SQL("GRANT SELECT ON {}.schema_history,{}.partition TO {}").format(
                sql.Identifier(domain), sql.Identifier(domain), sql.Identifier(f"da2_{domain}_app")))
        for service, (limit, domains) in BUDGET.items():
            role = sql.Identifier("taiko_" + service)
            cur.execute(
                sql.SQL("""CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
                NOREPLICATION NOBYPASSRLS CONNECTION LIMIT %s""").format(role),
                (limit,),
            )
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db, role))
            for domain in domains:
                cur.execute(
                    sql.SQL("GRANT {} TO {} WITH INHERIT FALSE, SET TRUE").format(
                        sql.Identifier(f"da2_{domain}_app"), role
                    )
                )
            for key, value in (
                ("statement_timeout", "30s"),
                ("lock_timeout", "5s"),
                ("idle_in_transaction_session_timeout", "15s"),
                ("search_path", "pg_catalog"),
            ):
                cur.execute(sql.SQL("ALTER ROLE {} SET {} = %s").format(role, sql.Identifier(key)), (value,))
        return budget


class Pool:
    """Bound concurrent acquisition and discard session state before re-use."""

    def __init__(self, service, size, *, retain=1, **target):
        if type(retain) is not int or not 1 <= retain <= size <= BUDGET[service][0]:
            raise ValueError("invalid pool")
        self.service = service
        self.slots = BoundedSemaphore(size)
        self.pool = ThreadedConnectionPool(
            retain, size, user="taiko_" + service, password=credential(service), connect_timeout=5, **target
        )

    @contextmanager
    def lease(self, domain, timeout=2):
        from da2.db import transaction

        with self.connection(domain, timeout) as conn, transaction(conn, domain) as cur:
            yield cur

    @contextmanager
    def connection(self, domain, timeout=2):
        if domain not in BUDGET[self.service][1]:
            raise ValueError("domain forbidden")
        if not self.slots.acquire(timeout=timeout):
            raise TimeoutError("pool saturated")
        conn = None
        try:
            conn = self.pool.getconn()
            yield conn
        finally:
            try:
                if conn is not None:
                    discard = True
                    try:
                        if not conn.closed:
                            conn.rollback()
                            conn.autocommit = True
                            with conn.cursor() as cur:
                                cur.execute("DISCARD ALL")
                            conn.autocommit = False
                            discard = False
                    finally:
                        self.pool.putconn(conn, close=discard)
            finally:
                self.slots.release()
