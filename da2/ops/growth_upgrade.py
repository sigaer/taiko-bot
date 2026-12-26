"""Verify or upgrade only Makina growth on a pinned PG16 primary."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
from uuid import UUID

from .access import BUDGET
from .production import CLUSTER, DATABASE, PORT, SOCKET
from .watch import DATA
from ..db import SQL, apply_migrations, migration_scripts

DDL = SQL / "growth.sql"
GATE = Path("/etc/taiko-da2")
ADMIN = "taiko-pg"
BASE_PINS = frozenset("""
    achievement_unlock activity continuous_adoption continuous_target_action crown_milestone cycle
    display_receipt equipped_title evidence_event growth_memory inventory_entitlement ledger_source
    legacy_milestone legacy_profile migration_run mission mission_replacement_history partition
    plan_generation player practice_delivery_sync practice_event practice_evidence_gap practice_first_grant
    practice_observation practice_pending_goal practice_preferences practice_sync_cursor practice_target
    practice_target_exposure profile purchase purchase_quote reward rule_config weekly_reward_budget
    weekly_reward_opportunity
""".split())
RUNTIME = "(run_id = (current_setting('taiko.run_id'::text))::uuid)"
PIN = "(run_id = ( SELECT da2_endpoint.authorized_run() AS authorized_run))"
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
    "makina_visit_request", "makina_intent_event",
)


def _endpoint(cur, pin, run):
    cur.execute("""SELECT current_database(),session_user,current_user,current_setting('data_directory'),
               current_setting('cluster_name'),current_setting('port'),current_setting('listen_addresses'),
               inet_server_addr(),pg_is_in_recovery(),system_identifier::text,
               current_setting('server_version_num')::int / 10000 FROM pg_control_system()""")
    if cur.fetchone() != (DATABASE, "taiko_db_admin", "taiko_db_admin", DATA, CLUSTER, str(PORT), "",
                          None, False, pin, 16):
        raise ValueError("unexpected PG16 primary")
    cur.execute("""SELECT count(*) FROM pg_roles WHERE rolname IN
                ('da2_growth_owner','da2_growth_app','da2_growth_loader')
                AND NOT (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)""")
    if cur.fetchone() != (3,):
        raise ValueError("unexpected growth role attributes")
    expected = {"taiko_" + name: "growth" in domains for name, (_, domains) in BUDGET.items()}
    cur.execute("""SELECT rolname,pg_has_role(rolname,'da2_growth_app','SET')
                   FROM pg_roles WHERE rolname=ANY(%s) AND rolcanlogin
                     AND NOT (rolinherit OR rolbypassrls OR rolcreaterole OR rolcreatedb
                              OR rolsuper OR rolreplication OR pg_has_role(rolname,'da2_growth_owner','SET')
                              OR pg_has_role(rolname,'da2_growth_loader','SET'))""", (list(expected),))
    if dict(cur.fetchall()) != expected:
        raise ValueError("unexpected service privileges")
    cur.execute("""SELECT FROM pg_proc p WHERE p.oid='da2_endpoint.authorized_run()'::regprocedure
                   AND p.prosecdef AND p.provolatile='s' AND p.prorettype='uuid'::regtype
                   AND has_function_privilege('da2_growth_app',p.oid,'EXECUTE')
                   AND has_schema_privilege('da2_growth_app','da2_endpoint','USAGE')""")
    if cur.fetchone() is None:
        raise ValueError("unexpected growth endpoint privileges")
    cur.execute("SELECT login,run_id::text FROM da2_endpoint.business_grant")
    if dict(cur) != dict.fromkeys(expected, run):
        raise ValueError("unexpected business grants")
    cur.execute("""SELECT c.relname FROM pg_class c
                   JOIN pg_policy p ON p.polrelid=c.oid AND p.polname='pinned_run' AND NOT p.polpermissive
                   WHERE c.relnamespace='growth'::regnamespace AND c.relrowsecurity AND c.relkind='r'
                     AND c.relowner='da2_growth_owner'::regrole
                     AND p.polroles=ARRAY['da2_growth_app'::regrole::oid] AND p.polcmd='*'
                     AND pg_get_expr(p.polqual,p.polrelid)=%s
                     AND pg_get_expr(p.polwithcheck,p.polrelid)=%s""", (PIN, PIN))
    pins = {row[0] for row in cur}
    if not BASE_PINS <= pins:
        raise ValueError("missing production growth pin")
    return pins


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


DEFINITIONS = "3b4f831affa7b7cb8b58bc53b6e848850fc7f3bf12c9c1ef13aad159c6469bf7"


def _definitions(cur):
    """PG16 canonical definitions, with names resolved under pg_catalog."""
    cur.execute("""SELECT c.relname,k.conname,pg_get_constraintdef(k.oid)
                   FROM pg_class c JOIN pg_constraint k ON k.conrelid=c.oid
                   WHERE c.relnamespace='growth'::regnamespace AND c.relname=ANY(%s)
                   UNION ALL
                   SELECT c.relname,'',pg_get_indexdef(c.oid) FROM pg_class c
                   WHERE c.relnamespace='growth'::regnamespace AND c.relkind='i' AND c.relname=ANY(%s)""",
                (list(TABLES), list(INDEXES)))
    return sha256(json.dumps(sorted(cur.fetchall()), separators=(",", ":")).encode()).hexdigest()


def _policies(cur, pins):
    cur.execute("""SELECT c.relname FROM pg_class c JOIN pg_policy b ON b.polrelid=c.oid
                   WHERE c.relnamespace='growth'::regnamespace AND b.polname='runtime'
                     AND b.polpermissive AND b.polcmd='*' AND b.polroles=ARRAY['da2_growth_app'::regrole::oid]
                     AND pg_get_expr(b.polqual,b.polrelid)=%s
                     AND (b.polwithcheck IS NULL OR pg_get_expr(b.polwithcheck,b.polrelid)=%s)""",
                (RUNTIME, RUNTIME))
    if not set(TABLES).issubset(pins.intersection(row[0] for row in cur)):
        raise ValueError("missing growth RLS or owner")
    cur.execute("""SELECT c.relname, p FROM pg_class c CROSS JOIN
                 unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) p
                 WHERE c.relnamespace='growth'::regnamespace AND c.relname=ANY(%s)
                   AND has_table_privilege('da2_growth_app',c.oid,p)""", (list(TABLES),))
    expected = {(table, mode) for table in TABLES for mode in ('SELECT','INSERT','UPDATE','DELETE')
                if not (mode in ('UPDATE','DELETE') and table in ('makina_visit','makina_visit_event'))
                and not (mode == 'DELETE' and table == 'makina_goal_hint')}
    if set(cur.fetchall()) != expected:
        raise ValueError("unexpected growth table grants")
    cur.execute("""SELECT 1 FROM pg_roles r CROSS JOIN pg_class c
                   WHERE c.relnamespace='growth'::regnamespace AND c.relname=ANY(%s)
                     AND (r.rolname LIKE 'da2_%%_app' OR r.rolname='da2_growth_loader' OR r.rolname=ANY(%s))
                     AND r.rolname<>'da2_growth_app' AND has_table_privilege(
                        r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') LIMIT 1""",
                (list(TABLES), ["taiko_" + name for name in BUDGET]))
    if cur.fetchone() is not None:
        raise ValueError("unrelated roles have growth grants")
    cur.execute("""SELECT has_sequence_privilege('da2_growth_app','growth.makina_visit_id_seq','USAGE'),
                          has_sequence_privilege('da2_growth_app','growth.makina_visit_id_seq','SELECT,UPDATE')""")
    if cur.fetchone() != (True, False):
        raise ValueError("unexpected visit sequence grants")
    cur.execute("""SELECT FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
                   WHERE c.relnamespace='growth'::regnamespace AND c.relname=ANY(%s)
                     AND (c.relowner<>'da2_growth_owner'::regrole OR
                          a.grantee<>c.relowner AND (a.grantee<>'da2_growth_app'::regrole OR a.is_grantable))
                   UNION ALL
                   SELECT FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
                   WHERE c.relnamespace='growth'::regnamespace AND c.relname=ANY(%s)
                     AND a.attacl IS NOT NULL AND cardinality(a.attacl)>0""",
                ([*TABLES, "makina_visit_id_seq"], list(TABLES)))
    if cur.fetchone() is not None:
        raise ValueError("unexpected growth ACL")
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
    if (definitions := _definitions(cur)) != DEFINITIONS:
        raise ValueError("unexpected growth definitions " + definitions)


def upgrade(conn, pin, run, *, apply=False):
    """Fail before commit if the exact target or any preserved version fails verification."""
    run = str(UUID(run))
    scripts = migration_scripts("growth", DDL)
    if len(scripts) != 10:
        raise ValueError("incomplete or unreviewed growth release")
    with conn, conn.cursor() as cur:
        if not apply:
            cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL lock_timeout='3s'; SET LOCAL search_path=pg_catalog")
        cur.execute("SELECT pg_advisory_xact_lock(200214)")
        pins = _endpoint(cur, pin, run)
        before, runs = _versions(cur, run, scripts)
        if apply and before < len(scripts):
            # Every production growth session validates migration_run before
            # touching the ledger. Keep other domains available throughout.
            cur.execute("LOCK TABLE growth.migration_run IN ACCESS EXCLUSIVE MODE")
            if (before, runs) != _versions(cur, run, scripts):
                raise ValueError("growth changed during preflight")
            apply_migrations(cur, "growth", scripts)
            cur.execute("RESET ROLE")
            pins = _endpoint(cur, pin, run)
        after, actual = _versions(cur, run, scripts)
        expected = {key: (after if ok and value == before else value, ok)
                    for key, (value, ok) in runs.items()}
        if actual != expected or (apply and after != len(scripts)):
            raise ValueError("unexpected runtime version changes")
        if after == len(scripts):
            _policies(cur, pins)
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
