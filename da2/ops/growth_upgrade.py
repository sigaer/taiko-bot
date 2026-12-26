"""Verify or upgrade only Makina growth on a pinned PG16 primary."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
from uuid import UUID

from .growth_permissions import verify_access, verify_endpoint
from .growth_structure import verify_definitions
from .production import CLUSTER, DATABASE, GROWTH_RUNTIME_VERSION, PORT, SOCKET
from .watch import DATA
from ..db import SQL, apply_migrations, migration_scripts

DDL = SQL / "growth.sql"
GATE = Path("/etc/taiko-da2")
ADMIN = "taiko-pg"
# In addition to one primary key each, expect this many FKs, unique and check constraints.
TABLES = {
    "makina_goal_hint": (1, 0, 0),
    "makina_visit": (1, 1, 1),
    "makina_visit_event": (1, 0, 0),
    "makina_setting": (1, 0, 0),
    "equipped_item": (1, 0, 0),
    "personal_memory": (1, 1, 2),
    "practice_checklist": (2, 0, 1),
    "makina_review": (1, 0, 3),
    "makina_send_intent": (1, 0, 1),
    "makina_progress": (1, 0, 1),
}
INDEXES = (
    "visit_player_time", "visit_copy_time", "practice_event_publication", "practice_event_target",
    "practice_event_chart_order", "practice_event_observed", "practice_target_recent", "memory_order",
    "memory_kind", "checklist_order", "practice_event_kind_order", "practice_event_chart_time",
    "makina_visit_request", "makina_intent_event", "practice_event_revision",
)


def _endpoint(cur, pin, run):
    cur.execute("""SELECT current_database(),session_user,current_user,current_setting('data_directory'),
               current_setting('cluster_name'),current_setting('port'),current_setting('listen_addresses'),
               inet_server_addr(),pg_is_in_recovery(),system_identifier::text,
               current_setting('server_version_num')::int / 10000 FROM pg_control_system()""")
    if cur.fetchone() != (DATABASE, "taiko_db_admin", "taiko_db_admin", DATA, CLUSTER, str(PORT), "",
                          None, False, pin, 16):
        raise ValueError("unexpected PG16 primary")
    verify_endpoint(cur, run)


def _versions(cur, run, scripts):
    cur.execute("SELECT version,checksum FROM growth.schema_history ORDER BY version")
    history = cur.fetchall()
    version = len(history)
    if (version < 5 or version > len(scripts)
            or history != [(i, sha256(body.encode()).hexdigest()) for i, body in enumerate(scripts[:version], 1)]):
        raise ValueError("unexpected growth schema history or checksum")
    cur.execute("""SELECT r.run_id::text,r.schema_version,
                r.source_system='runtime' AND r.source_snapshot=r.run_id::text AND r.mapping_version='business-1'
                AND EXISTS(SELECT FROM growth.partition p WHERE p.run_id=r.run_id AND p.partition_key='runtime')
                AND NOT EXISTS(SELECT FROM growth.partition p WHERE p.run_id=r.run_id AND p.status<>'verified')
                FROM growth.migration_run r""")
    runs = {key: (v, eligible) for key, v, eligible in cur}
    if runs.get(run) != (version, True):
        raise ValueError("target runtime not fully verified at the installed version")
    return version, runs


def _structure(cur):
    cur.execute("""SELECT c.relname FROM pg_class c JOIN pg_index i ON i.indexrelid=c.oid
                   WHERE c.relnamespace='growth'::regnamespace AND i.indisvalid AND i.indisready""")
    if not set(INDEXES).issubset(row[0] for row in cur):
        raise ValueError("missing growth indexes")
    cur.execute("""SELECT c.relname, count(*) FILTER(WHERE k.contype='f'),
                          count(*) FILTER(WHERE k.contype='u'), count(*) FILTER(WHERE k.contype='c')
                   FROM pg_class c JOIN pg_constraint k ON k.conrelid=c.oid
                   WHERE c.relnamespace='growth'::regnamespace AND c.relname=ANY(%s)
                   GROUP BY c.relname HAVING count(*) FILTER(WHERE k.contype='p')=1""", (list(TABLES),))
    if {table: tuple(counts) for table, *counts in cur} != TABLES:
        raise ValueError("unexpected growth constraints")
    cur.execute("""SELECT 1 FROM pg_constraint
                   WHERE connamespace='growth'::regnamespace AND NOT convalidated LIMIT 1""")
    if cur.fetchone() is not None:
        raise ValueError("unvalidated growth constraint")


def upgrade(conn, pin, run, *, apply=False):
    """Fail before commit if the exact target or any preserved version fails verification."""
    run = str(UUID(run))
    scripts = migration_scripts("growth", DDL)
    if len(scripts) != GROWTH_RUNTIME_VERSION:
        raise ValueError("incomplete or unreviewed growth release")
    with conn, conn.cursor() as cur:
        if not apply:
            cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL lock_timeout='3s'; SET LOCAL search_path=pg_catalog")
        cur.execute("SELECT pg_advisory_xact_lock(200214)")
        _endpoint(cur, pin, run)
        before, runs = _versions(cur, run, scripts)
        verify_access(cur, before)
        if before < len(scripts):
            verify_definitions(cur, before)
        if apply and before < len(scripts):
            # Every production growth session validates migration_run before
            # touching the ledger. Keep other domains available throughout.
            cur.execute("LOCK TABLE growth.migration_run IN ACCESS EXCLUSIVE MODE")
            if (before, runs) != _versions(cur, run, scripts):
                raise ValueError("growth changed during preflight")
            apply_migrations(cur, "growth", scripts)
            cur.execute("RESET ROLE")
            _endpoint(cur, pin, run)
        after, actual = _versions(cur, run, scripts)
        expected = {key: (after if ok and value == before else value, ok)
                    for key, (value, ok) in runs.items()}
        if actual != expected or (apply and after != len(scripts)):
            raise ValueError("unexpected runtime version changes")
        if after == len(scripts):
            _structure(cur)
            verify_definitions(cur, after)
            if before != after:
                verify_access(cur, after)
        return dict(before=before, after=after, target=len(scripts), applied=apply,
                    advanced=sum(actual[key] != runs[key] for key in runs))


def main():
    import psycopg2

    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    parser.add_argument("--system-id", required=True)
    parser.add_argument("--run-id", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if (os.geteuid() != pwd.getpwnam(ADMIN).pw_uid
            or any(k.startswith(("PG", "DA2_TEST_", "TAIKO_DB_")) for k in os.environ)
            or "TAIKO_ALLOW_TEST_DB_MUTATION" in os.environ
            or os.path.lexists("/run/taiko-da2-edge.open")
            or not all((GATE / name).is_file() and not (GATE / name).is_symlink()
                       for name in ("maintenance", "accepted-run.env", "internal.env"))
            or any(Path(p).resolve(strict=True) != Path(p) for p in (SOCKET, DATA, GATE))
            or Path(SOCKET).stat().st_mode & 0o007
            or not (Path(SOCKET) / f".s.PGSQL.{PORT}").is_socket()):
        parser.error("pinned local PG release environment required")
    with closing(psycopg2.connect(host=SOCKET, port=PORT, user="taiko_db_admin", dbname=DATABASE,
                                  connect_timeout=4, passfile=str(GATE / "no-passfile"),
                                  options="-c search_path=pg_catalog -c lock_timeout=3000")) as conn:
        print(json.dumps(upgrade(conn, args.system_id, args.run_id, apply=args.apply)))


if __name__ == "__main__":
    main()
