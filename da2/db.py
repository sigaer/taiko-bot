"""Explicit migrations and isolated QA sessions. No runtime DSN or implicit fallback."""

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re

import psycopg2

SQL = Path(__file__).parent / "sql"
DOMAINS = (
    "score",
    "identity",
    "portfolio",
    "product",
    "growth",
    "principal",
    "catalog",
    "contracts",
    "annual",
    "community",
    "admin",
    "ugc",
    "control",
    "compute",
    "archive",
)


def check_domain(domain):
    if domain not in DOMAINS:
        raise ValueError("unknown domain")


@contextmanager
def laboratory():
    if "TAIKO_DA2_MODE" in os.environ:
        raise ValueError("laboratory connection disabled")
    socket = Path(os.environ["DA2_TEST_SOCKET"]).resolve(strict=True)
    db = os.environ["DA2_TEST_DB"]
    if not re.fullmatch("da2_[a-z0-9_]+_test", db) or os.getenv("TAIKO_ALLOW_TEST_DB_MUTATION") != "1":
        raise ValueError("explicit isolated test database required")
    conn = psycopg2.connect(
        host=str(socket),
        port=int(os.environ["DA2_TEST_PORT"]),
        dbname=db,
        user="da2_admin",
        connect_timeout=5,
        options="-c search_path=pg_catalog -c timezone=UTC",
    )
    try:
        with conn, conn.cursor() as cur:
            cur.execute("""SELECT current_database(),current_setting('data_directory'),
                         current_setting('listen_addresses'),inet_server_addr(),session_user""")
            if cur.fetchone() != (db, str(socket / "db"), "", None, "da2_admin"):
                raise ValueError("unexpected database, socket or server")
        yield conn
    finally:
        conn.close()


def migration_scripts(domain, ddl):
    check_domain(domain)
    paths = sorted(Path(ddl).parent.glob(domain + "_[0-9][0-9][0-9].sql"))
    if domain == "growth" and any(path.name != f"growth_{i:03}.sql" for i, path in enumerate(paths, 3)):
        raise ValueError("missing growth migration")
    return [(SQL / "foundation.sql").read_text().replace("@", domain), Path(ddl).read_text(),
            *(path.read_text() for path in paths)]


def install(conn, domain, ddl):
    scripts = migration_scripts(domain, ddl)
    with conn, conn.cursor() as cur:
        owner, loader, app = (f"da2_{domain}_{x}" for x in ("owner", "loader", "app"))
        cur.execute("SELECT pg_advisory_xact_lock(200214)")
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        for role in (owner, loader, app):
            cur.execute(
                "SELECT rolcanlogin,rolsuper,rolcreaterole,rolcreatedb,rolbypassrls FROM pg_roles WHERE rolname=%s",
                (role,),
            )
            existing = cur.fetchone()
            if existing is None:
                cur.execute(f"CREATE ROLE {role} NOLOGIN NOINHERIT")
            elif any(existing):
                raise ValueError("unexpected role privileges")
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {domain} AUTHORIZATION {owner}")
        cur.execute(f"SET LOCAL ROLE {owner}")
        cur.execute(f"GRANT USAGE ON SCHEMA {domain} TO {loader},{app}")
        apply_migrations(cur, domain, scripts)


def apply_migrations(cur, domain, scripts):
    """Apply verified versions as the owner, in the caller's locked transaction."""
    check_domain(domain)
    owner = f"da2_{domain}_owner"
    cur.execute(f"SET LOCAL ROLE {owner}")
    cur.execute("SELECT to_regclass(%s)", (domain + ".schema_history",))
    history = {}
    if cur.fetchone()[0]:
        cur.execute(f"SELECT version,checksum FROM {domain}.schema_history")
        history = dict(cur.fetchall())
        if sorted(history) != list(range(1, len(history) + 1)) or len(history) > len(scripts):
            raise ValueError("unexpected schema history")
    for version, script in enumerate(scripts, 1):
        digest = sha256(script.encode()).hexdigest()
        if version in history:
            if history[version] != digest:
                raise ValueError("migration checksum changed")
            continue
        # Only the provisioning role may reference the pinned endpoint when
        # creating restrictive policies. Do not grant it to a domain owner.
        pin_growth = domain == "growth" and version == 10
        if (domain == "contracts" and version > 1) or pin_growth:
            cur.execute("RESET ROLE")
        cur.execute(script)
        if pin_growth:
            cur.execute(f"SET LOCAL ROLE {owner}")
        cur.execute(
            f"INSERT INTO {domain}.schema_history(version,checksum) VALUES (%s,%s)", (version, digest)
        )
        if domain == 'growth' and version >= 6:
            # These additive migrations preserve every earlier runtime fact.
            # Advance only the verified runtime contract in the same
            # transaction, after the FK target exists. Never relabel imports.
            cur.execute("""UPDATE growth.migration_run r SET schema_version=%s
                           WHERE r.schema_version=%s AND r.source_system='runtime'
                             AND r.source_snapshot=r.run_id::text AND r.mapping_version='business-1'
                             AND EXISTS (SELECT FROM growth.partition p WHERE p.run_id=r.run_id
                                         AND p.partition_key='runtime' AND p.status='verified')
                             AND NOT EXISTS (SELECT FROM growth.partition p WHERE p.run_id=r.run_id
                                             AND p.status<>'verified')""", (version, version - 1))


def transaction_setup(conn, domain, role="app"):
    """Validate the lease before entering a transaction, including for a batched service check."""
    check_domain(domain)
    if role not in ("loader", "app") or conn.get_transaction_status() != 0:
        raise ValueError("requires an idle dedicated connection")
    return f"SET LOCAL ROLE da2_{domain}_{role}; SET LOCAL search_path = pg_catalog;"


@contextmanager
def transaction(conn, domain, role="app"):
    setup = transaction_setup(conn, domain, role)
    with conn, conn.cursor() as cur:
        cur.execute(setup)
        yield cur
