"""Install the six-table DA2 slim model.

The installer is deliberately separate from the one-time data migration.  It
can be applied before the write freeze and has no business data dependency.
"""

from pathlib import Path

from da2.db import transaction

SCHEMA = "da2_slim"
OWNER = "da2_score_owner"
APP_ROLES = ("da2_score_app", "da2_catalog_app", "da2_catalog_loader", "da2_catalog_owner")
TABLES = ("song", "chart", "song_external_id", "score_source", "score_snapshot", "chart_score")
SQL = Path(__file__).resolve().parent / "sql"


def _tables(conn):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname=%s AND c.relkind='r'""",
            (SCHEMA,),
        )
        return {row[0] for row in cur}


def install(conn):
    """Create the model and its grants in one transaction.

    Requires an administrative connection for the schema/owner step; ordinary
    application roles can neither create nor alter this schema.
    """
    with conn, conn.cursor() as cur:
        cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", ([OWNER, *APP_ROLES],))
        present = {row[0] for row in cur}
        if set([OWNER, *APP_ROLES]) - present:
            raise ValueError("missing DA2 slim roles: " + ", ".join(sorted(set([OWNER, *APP_ROLES]) - present)))
        existing = _tables(conn)
        if existing and existing != set(TABLES):
            raise ValueError("partial DA2 slim schema")
        if not existing:
            cur.execute(f"CREATE SCHEMA {SCHEMA} AUTHORIZATION {OWNER}")
            cur.execute("REVOKE CREATE ON SCHEMA da2_slim FROM PUBLIC")
            cur.execute(f"SET LOCAL ROLE {OWNER}")
            cur.execute((SQL / "schema.sql").read_text(encoding="utf-8"))
            cur.execute("RESET ROLE")
        cur.execute(
            "GRANT USAGE ON SCHEMA da2_slim TO da2_score_app, da2_catalog_app, "
            "da2_catalog_loader, da2_catalog_owner"
        )
        cur.execute(
            """GRANT SELECT ON da2_slim.song, da2_slim.chart, da2_slim.song_external_id
               TO da2_score_app, da2_catalog_app"""
        )
        cur.execute(
            """GRANT SELECT, INSERT, UPDATE, DELETE ON da2_slim.song, da2_slim.chart,
                   da2_slim.song_external_id TO da2_catalog_app, da2_catalog_loader,
                   da2_catalog_owner"""
        )
        cur.execute("GRANT SELECT ON da2_slim.chart_score TO da2_catalog_owner")
        cur.execute(
            """GRANT SELECT, INSERT, UPDATE, DELETE ON da2_slim.score_source,
                   da2_slim.score_snapshot, da2_slim.chart_score TO da2_score_app"""
        )
    return True


def install_runtime(conn):
    """Install catalog/admission adapters that write the slim model.

    This is the cutover-facing replacement of the old catalog publication and
    source-admission functions.  Run it after the source migration; the
    recommendation daily archive adapter needs the new source identities.
    It does not delete any old table.
    """
    previous = conn.autocommit
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute((SQL / "admission.sql").read_text(encoding="utf-8"))
            cur.execute((SQL / "catalog_runtime.sql").read_text(encoding="utf-8"))
            cur.execute((SQL / "chart_registry.sql").read_text(encoding="utf-8"))
            cur.execute((SQL / "song_views.sql").read_text(encoding="utf-8"))
            cur.execute((SQL / "admin_catalog.sql").read_text(encoding="utf-8"))
            cur.execute((SQL / "daily_measurement.sql").read_text(encoding="utf-8"))
    finally:
        conn.autocommit = previous
    return True
