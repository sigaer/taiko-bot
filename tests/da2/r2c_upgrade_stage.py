"""Isolated fresh interpreter for each code version and each administrative step."""
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2 import extensions, sql

TREE = Path.cwd()
HERE = Path(__file__).resolve().parent
STAGED = os.environ.get("R2C_STAGED_BOT") == "1"
FIXTURES = TREE.parent if STAGED else TREE
sys.path[:0] = [str(TREE), str(FIXTURES / "tests/makina"), str(TREE / "packages/taiko-application/src"),
                str(TREE / "packages/python-memory-runtime"), str(HERE)]

from da2.ops import production
from da2.ops.access import BUDGET, provision

WORK = Path(os.environ["QA_RUN_TMPDIR"])
SOCKET = Path(os.environ["R2C_SOCKET"])
RUN, OTHER, PARTIAL, ARCHIVE = (os.environ["R2C_" + s] for s in ("RUN", "FOREIGN", "PARTIAL", "ARCHIVE"))
DB = os.environ["R2C_DATABASE"]
CLUSTER = os.environ["R2C_CLUSTER"]
PORT = int(os.environ["R2C_PORT"])
CREDENTIALS = Path(os.environ["CREDENTIALS_DIRECTORY"])


def admin():
    return closing(psycopg2.connect(host=str(SOCKET), port=PORT, dbname=DB, user="taiko_db_admin",
                                    passfile="/run/r2c-no-passfile", options="-c search_path=pg_catalog"))


def verify_lab():
    for ns in ("mnt", "net"):
        assert os.readlink("/proc/self/ns/" + ns) != os.readlink("/proc/1/ns/" + ns)
    assert __debug__ and TREE == Path(production.__file__).resolve().parents[2]
    if STAGED:
        from taiko_bot.makina.release_calendar import ANCHOR
        assert TREE == WORK / "staged/bot" and ANCHOR == int(os.environ["R2C_START"])
    assert DB == "da2_r2c_test" and CLUSTER == "r2c-upgrade" and PORT == 56947
    for path, prefix in ((SOCKET, "r2c-pg."), (WORK, "r2c-qa.")):
        assert path == path.resolve(strict=True) and path.parent == Path("/var/tmp")
        assert path.name.startswith(prefix) and not (path.stat().st_mode & 0o077)
    assert CREDENTIALS == WORK / "secrets"
    with admin() as conn, conn.cursor() as cur:
        cur.execute("""SELECT current_database(),current_setting('data_directory'),current_setting('cluster_name'),
                       current_setting('listen_addresses'),inet_server_addr(),session_user,system_identifier::text
                       FROM pg_control_system()""")
        *identity, pin = cur.fetchone()
        assert identity == [DB, str(SOCKET / "db"), CLUSTER, "", None, "taiko_db_admin"]
    # Only the endpoint is replaced. Service pool authentication, system ID,
    # login name, run grants, read/write gate and version checks are real.
    production.SOCKET, production.PORT = str(SOCKET), PORT
    production.DATABASE, production.CLUSTER = DB, CLUSTER
    return pin


def init(size=30):
    from da2 import bootstrap, catalog, catalog_store, control, growth_rules, runtime
    from da2.slim import install as slim
    from taiko_bot.services.sync_dispatch_targets import get_sync_targets

    scripts = TREE / "maintenance/da2/production"
    with admin() as conn:
        bootstrap.prepare(conn)
        slim.install(conn)
        catalog_store.install(conn)
        rules = {key: (TREE / "taiko_bot/makina" / key).read_bytes() for key in growth_rules.FILES}
        for domain in sorted({d for _, domains in BUDGET.values() for d in domains}):
            runtime.activate(conn, domain, RUN, rules=rules if domain == "growth" else None)
        runtime.activate(conn, "growth", OTHER)
        runtime.activate(conn, "growth", PARTIAL)
        control.seed(conn, RUN, "fixture", "0.40.1", 10, 30, get_sync_targets())
        songs = json.dumps([dict(id=i, song_name=f"合成曲 {i}", shelf_status=0, level_4=6)
                            for i in range(1, size + 1)]).encode()
        catalog.seed(conn, RUN, dict(zip(catalog.FILES, (
            songs, songs, b'{"songs":{},"const_table":{}}', b'[]', b'id,title,level\n'), strict=True)))
        provision(conn)
        with conn, conn.cursor() as cur:
            cur.execute("SELECT max(version) FROM growth.schema_history")
            assert cur.fetchone() == (5,)
            cur.execute("INSERT INTO growth.migration_run VALUES(%s,'fixture','archived','ledger-v1',5)", (ARCHIVE,))
            cur.execute("UPDATE growth.partition SET status='quarantined' WHERE run_id=%s", (PARTIAL,))
            cur.execute("INSERT INTO growth.player VALUES('10001',1,'{}','{}',%s)", (OTHER,))
            cur.execute((scripts / "run_scope.sql").read_text())
            for name in BUDGET:
                role = "taiko_" + name
                cur.execute("INSERT INTO da2_endpoint.business_grant(login,run_id) VALUES(%s,%s)", (role, RUN))
                secret = secrets.token_urlsafe(48)
                (CREDENTIALS / ("da2-" + name)).write_text(secret)
                verifier = extensions.encrypt_password(secret, role, conn, algorithm="scram-sha-256")
                cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(role)), (verifier,))
                cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(sql.Identifier(role)))
            cur.execute("GRANT USAGE ON SCHEMA principal TO da2_score_app,da2_score_owner")
            cur.execute("GRANT SELECT ON principal.bindings,principal.binding_states TO da2_score_app,da2_score_owner")
            cur.execute((scripts / "source_scope.sql").read_text())
            cur.execute((scripts / "delivery_receipt.sql").read_text())
        conn.autocommit = True
        with conn.cursor() as cur:
            origins = (scripts / "wahlap.sql").read_text().split("CREATE OR REPLACE FUNCTION score.admit_wahlap")[0]
            cur.execute(origins + "COMMIT;")
            for path in (scripts / "history.sql", scripts / "history_cursor.sql",
                         slim.SQL / "daily_measurement.sql", slim.SQL / "admission.sql"):
                cur.execute(path.read_text())
            cur.execute("ALTER TABLE score.native_origin OWNER TO da2_score_owner")
            cur.execute("SELECT version()")
            print(cur.fetchone()[0].split(" on ")[0], "growth 5, five credentialed logins, pinned run")


def service(pin):
    os.environ.update(TAIKO_DA2_MODE="production", TAIKO_DA2_RUN_ID=RUN, TAIKO_DA2_SERVICE="bot",
                      TAIKO_DA2_SYSTEM_ID=pin, TAIKO_DA2_INTERNAL_RUN=RUN, HOST="127.0.0.1")


def pooled_slots(pin):
    """Check the login, pool return and lock release on both installed code revisions."""
    from da2.growth import calculation_slot

    service(pin)
    with admin() as monitor:
        def locks():
            with monitor, monitor.cursor() as cur:
                cur.execute("""SELECT l.mode, a.state, a.xact_start IS NULL
                               FROM pg_locks l JOIN pg_stat_activity a USING(pid)
                               WHERE l.locktype='advisory' AND l.objsubid=1 AND l.granted
                                 AND (l.classid::bigint << 32 | l.objid::bigint)
                                  IN (hashtextextended(%s,0),hashtextextended(%s,0)) ORDER BY 1""",
                            (RUN + "/portfolio-priority", RUN + "/portfolio-worker"))
                return cur.fetchall()

        class Cancelled(Exception):
            pass

        for i in range(12):
            interactive = bool(i % 2)
            expected = [("ExclusiveLock", "idle", True)]
            if interactive:
                expected.append(("ShareLock", "idle", True))
            try:
                with calculation_slot(interactive, .005):
                    assert locks() == expected
                    if i % 4 < 2:
                        raise Cancelled
            except Cancelled:
                pass
            assert not locks()
    print("Pooled bot: 12 calculation returns and cancellations, no leftover locks")


def snapshots(conn):
    from restore import checks

    # Cover the endpoint, SLIM, all additional user tables and sequence state
    # in addition to restore.checks' ordered comparison of registered domains.
    result = checks(conn)
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT n.nspname,c.relname,c.relkind,pg_get_userbyid(c.relowner),
                       coalesce(c.relacl,acldefault(c.relkind,c.relowner))::text
                       FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                       WHERE c.relkind IN ('r','S') AND n.nspname NOT LIKE 'pg_%'
                         AND n.nspname <> 'information_schema' ORDER BY 1,2""")
        for schema, name, kind, owner, acl in cur.fetchall():
            key = schema + "." + name
            if key in result:
                continue
            stmt = "SELECT last_value,is_called FROM {}" if kind == "S" else "SELECT t::text FROM {} t ORDER BY 1"
            cur.execute(sql.SQL(stmt).format(sql.Identifier(schema, name)))
            result[key] = owner, acl, sha256(repr(cur.fetchall()).encode()).hexdigest()
    return result


def backup(migration, pin):
    """A real compressed backup, restored into a new database on the same disposable server."""
    tools = Path(os.environ["R2C_TOOLS"])
    destination = "da2_r2c_recovery_test"
    dump = WORK / "before.dump"
    with admin() as conn:
        expected = snapshots(conn)
    args = ["-h", SOCKET, "-p", str(PORT), "-U", "taiko_db_admin", "-w"]

    def pg(name, *options):
        subprocess.run([tools / name, *args, *options], check=True, timeout=60)

    pg("pg_dump", "-Fc", "-Z1", "-f", dump, DB)
    pg("createdb", destination)
    try:
        pg("pg_restore", "--exit-on-error", "-d", destination, dump)
        # Exercise each *committed* intermediate state with a separate bot
        # login. Restore the same small dump again for the independent v8 path.
        with closing(psycopg2.connect(host=str(SOCKET), port=PORT, dbname=destination,
                                      user="taiko_db_admin", options="-c search_path=pg_catalog")) as restored:
            reject_intermediate(restored, destination, pin)
        pg("dropdb", destination)
        pg("createdb", destination)
        pg("pg_restore", "--exit-on-error", "-d", destination, dump)
        with closing(psycopg2.connect(host=str(SOCKET), port=PORT, dbname=destination,
                                      user="taiko_db_admin", options="-c search_path=pg_catalog")) as restored:
            check = snapshots(restored)
            assert check == expected, [(k, expected.get(k), check.get(k)) for k in set(expected) | set(check)
                                       if expected.get(k) != check.get(k)][:4]
            earlier_candidate(restored, migration, destination, pin)
        print("Restored and compared", len(expected), "relations,", dump.stat().st_size, "bytes")
    finally:
        pg("dropdb", destination)
        dump.unlink()


def earlier_candidate(conn, migration, destination, pin):
    """An earlier candidate may have stopped before the provisioned pin migration."""
    from da2.db import SQL, install
    from unittest.mock import patch

    old = WORK / "older-candidate"
    old.mkdir()
    from da2.db import apply_migrations, migration_scripts
    from da2.ops.growth_permissions import verify_access
    from da2.ops.growth_structure import verify_definitions

    scripts = migration_scripts("growth", SQL / "growth.sql")
    # Verify every intermediate schema on an actual restored v5 snapshot.
    # Discard this experiment before rehearsing the v8 upgrade independently.
    try:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL search_path=pg_catalog")
            for version in range(5, 12):
                apply_migrations(cur, "growth", scripts[:version])
                cur.execute("RESET ROLE")
                verify_definitions(cur, version)
                verify_access(cur, version)
    finally:
        conn.rollback()
    print("Verified all growth definitions and privileges v5 through v11 on the restored database")
    for file in SQL.glob("growth*.sql"):
        if file.name <= "growth_008.sql":
            (old / file.name).write_bytes(file.read_bytes())
    install(conn, "growth", old / "growth.sql")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT max(version) FROM growth.schema_history")
        assert cur.fetchone() == (8,)
        cur.execute("""SELECT FROM pg_policy WHERE polrelid='growth.makina_visit'::regclass
                       AND polname='pinned_run'""")
        assert cur.fetchone() is None
    with patch.object(migration, "DATABASE", destination):
        result = migration.upgrade(conn, pin, RUN, apply=True)
        assert result["before"] == 8 and result["after"] == 11 and result["advanced"] == 2
    print("Restored copy also verified the intermediate 5 -> 8 -> 11 path")


def reject_intermediate(conn, destination, pin):
    from unittest.mock import patch
    from da2.db import SQL, apply_migrations, migration_scripts
    from r2c_upgrade_policies import reject_old
    scripts = migration_scripts("growth", SQL / "growth.sql")
    with patch.object(production, "DATABASE", destination):
        for version in range(5, 11):
            with conn, conn.cursor() as cur:
                apply_migrations(cur, "growth", scripts[:version])
            reject_old(production, pin, RUN, version)


def cli(migration, pin, mode):
    # Invoke the real CLI, including the maintenance markers and peer/admin
    # validation. Only the local paths and peer user belong to this sandbox.
    from contextlib import redirect_stdout
    from io import StringIO
    import pwd
    from unittest.mock import patch

    gate = WORK / "release"
    gate.mkdir(exist_ok=True)
    for name in ("maintenance", "accepted-run.env", "internal.env"):
        (gate / name).touch()
    argv = ["growth_upgrade", "--scope", "taiko-full", "--system-id", pin, "--run-id", RUN, mode]
    stream = StringIO()
    with (patch.object(sys, "argv", argv), patch.object(migration, "GATE", gate),
          patch.object(migration, "ADMIN", pwd.getpwuid(os.geteuid()).pw_name), redirect_stdout(stream)):
        migration.main()
    return json.loads(stream.getvalue())


def upgrade(pin, phase):
    from da2.ops import growth_upgrade as migration

    migration.DATA = str(SOCKET / "db")
    with admin() as conn:
        if phase == "candidate":
            backup(migration, pin)
            test_failure(conn, migration, pin)
        result = cli(migration, pin, "--dry-run")
        assert not result["applied"]
        assert result["before"] == result["after"] == (5 if phase == "candidate" else 11)
        before = snapshots(conn)
        result = cli(migration, pin, "--apply")
        assert result["applied"]
        assert result["advanced"] == (2 if phase == "candidate" else 0)
        assert result["after"] == 11
        after = snapshots(conn)
        for key in before:
            if key not in ("growth.migration_run", "growth.schema_history"):
                assert before[key] == after[key], key
        if phase == "candidate":
            test_postflight(conn, migration, pin)
        assert cli(migration, pin, "--apply")["advanced"] == 0
        assert cli(migration, pin, "--dry-run")["after"] == 11
        assert snapshots(conn) == after
        with conn, conn.cursor() as cur:
            cur.execute("SELECT run_id::text,schema_version FROM growth.migration_run")
            assert dict(cur) == {RUN: 11, OTHER: 11, PARTIAL: 5, ARCHIVE: 5}
        print(result, "preserved", len(before), "relations")


def test_postflight(conn, migration, pin):
    from pytest import raises

    for fault, expected in (
        ("DROP POLICY pinned_run ON growth.makina_progress", "missing growth RLS"),
        ("ALTER POLICY runtime ON growth.makina_progress USING (true)", "missing growth RLS"),
        ("GRANT SELECT ON growth.personal_memory TO taiko_viewer", "unrelated roles"),
        ("GRANT DELETE ON growth.makina_visit TO da2_growth_app", "unexpected growth table grants"),
        ("REVOKE USAGE ON SEQUENCE growth.makina_visit_id_seq FROM da2_growth_app", "unexpected visit sequence"),
        ("ALTER TABLE growth.makina_review DROP CONSTRAINT makina_review_revision_check", "unexpected growth constraints"),
        ("ALTER TABLE growth.player ADD CHECK (created_at>0) NOT VALID", "unvalidated growth constraint"),
        ("GRANT USAGE ON SEQUENCE growth.makina_visit_id_seq TO da2_score_app", "unexpected growth ACL"),
        ("GRANT SELECT(value) ON growth.makina_setting TO da2_score_app", "unexpected growth ACL"),
        ("GRANT UPDATE ON growth.makina_setting TO da2_growth_app WITH GRANT OPTION", "unexpected growth ACL"),
        ("DROP INDEX growth.practice_event_revision; CREATE INDEX practice_event_revision"
         " ON growth.practice_event(run_id,player,event_key)", "unexpected growth definitions"),
        ("DROP INDEX growth.makina_visit_request; CREATE INDEX makina_visit_request"
         " ON growth.makina_visit(run_id)", "unexpected growth definitions"),
        ("ALTER TABLE growth.makina_review DROP CONSTRAINT makina_review_revision_check,"
         " ADD CONSTRAINT makina_review_revision_check CHECK(true)", "unexpected growth definitions"),
    ):
        with conn.cursor() as cur:
            cur.execute(fault)
        with raises(ValueError, match=expected):
            migration.upgrade(conn, pin, RUN, apply=True)
    print("Rejected malformed pins, runtime scope, grants, visit sequence and constraints")


def test_failure(conn, migration, pin):
    from da2.db import SQL, install
    import pytest

    before = snapshots(conn)
    with pytest.raises(ValueError, match="unexpected PG16"):
        migration.upgrade(conn, "0", RUN, apply=True)
    with pytest.raises(ValueError, match="business grants"):
        migration.upgrade(conn, pin, OTHER, apply=True)
    # Corrupt one check at a time. The failed preflight rolls the deliberate
    # fault back with its transaction, before any schema changes can commit.
    for statement, args, message in (
        ("DROP POLICY pinned_run ON growth.player", (), "missing production growth pin"),
        ("GRANT da2_growth_app TO taiko_viewer", (), "unexpected service privileges"),
        ("ALTER TABLE growth.reward ALTER COLUMN exp DROP NOT NULL", (), "unexpected growth definitions"),
        ("ALTER SEQUENCE growth.reward_id_seq INCREMENT BY 2", (), "unexpected growth definitions"),
        ("ALTER TABLE growth.practice_event DISABLE TRIGGER ALL", (), "unexpected growth definitions"),
        ("ALTER FUNCTION da2_endpoint.authorized_run() VOLATILE", (), "growth endpoint privileges"),
        ("GRANT SELECT ON da2_endpoint.business_grant TO taiko_timer", (), "growth endpoint ACL"),
        ("UPDATE growth.partition SET status='quarantined' WHERE run_id=%s", (RUN,), "not fully verified"),
    ):
        with conn.cursor() as cur:
            cur.execute(statement, args)
        with pytest.raises(ValueError, match=message):
            migration.upgrade(conn, pin, RUN, apply=True)
        assert before == snapshots(conn)
    probe = WORK / "failure"
    probe.mkdir()
    ddl = probe / "growth.sql"
    for file in SQL.glob("growth*.sql"):
        (probe / file.name).write_bytes(file.read_bytes())
    (probe / "growth_007.sql").unlink()
    with pytest.raises(ValueError, match="missing growth migration"):
        install(conn, "growth", ddl)
    (probe / "growth_007.sql").write_bytes((SQL / "growth_007.sql").read_bytes())
    with ddl.open("a") as out:
        out.write("\n-- changed history\n")
    with pytest.raises(ValueError, match="checksum"):
        install(conn, "growth", ddl)
    ddl.write_bytes((SQL / ddl.name).read_bytes())
    for version in range(6, 12):
        file = probe / f"growth_{version:03}.sql"
        with file.open("a") as out:
            out.write("\nSELECT 1/0;\n")
        with pytest.raises(psycopg2.errors.DivisionByZero):
            install(conn, "growth", ddl)
        assert before == snapshots(conn)
        file.write_bytes((SQL / file.name).read_bytes())
    # A syntactically valid candidate may still be incomplete. Verification
    # must fail before commit, restoring every DDL and schema version.
    from unittest.mock import patch
    with (probe / "growth_009.sql").open("a") as out:
        out.write("\nDROP INDEX growth.practice_event_chart_time;\n")
    with patch.object(migration, "DDL", ddl), pytest.raises(ValueError, match="missing growth indexes"):
        migration.upgrade(conn, pin, RUN, apply=True)
    assert snapshots(conn) == before
    # Hold the read lock used by live clients. Upgrade must abandon and
    # release every lock; no dormant database users are disconnected.
    with admin() as busy, busy.cursor() as cur:
        cur.execute("SELECT 1 FROM growth.migration_run")
        with pytest.raises(psycopg2.errors.LockNotAvailable):
            migration.upgrade(conn, pin, RUN, apply=True)
    assert snapshots(conn) == before
    print("Rejected bad cluster / run / pin / role / partition / numbering / checksum,"
          " six interrupted DDLs, failed postflight and live lock")


def check_report():
    """Execute the operator's exact aggregate SQL on the restored synthetic run."""
    # The administrative queries are shipped separately from the Bot.
    scripts = HERE.parents[1] / "maintenance/da2"
    body = (scripts / "growth_status.sql").read_text()
    result = subprocess.run(
        [Path(os.environ["R2C_TOOLS"]) / "psql", "-h", SOCKET, "-p", str(PORT),
         "-U", "taiko_db_admin", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-v", "run=" + RUN,
         "-v", "week=" + os.environ["R2C_START"], DB],
        input=body, capture_output=True, text=True, check=True, timeout=20)
    rows = result.stdout.splitlines()
    assert rows[0] == "11|verified" and rows[-2:] == ["0", "0"], rows
    monday = int(os.environ['R2C_START'])
    assert rows[1] == datetime.fromtimestamp(monday, ZoneInfo('Asia/Shanghai')).date().isoformat(), rows
    for wrong in (monday + 8 * 3600, monday * 1000):
        args = [f'week={wrong}' if str(item).startswith('week=') else item for item in result.args]
        sample = subprocess.run(args, input=body, capture_output=True, text=True, timeout=20)
        assert sample.returncode == 3 and not sample.stdout.strip(), sample
    followup = (scripts / "growth_followup.sql").read_text()
    sample = subprocess.run(result.args, input=followup, capture_output=True, text=True, check=True, timeout=20)
    for line in sample.stdout.splitlines():
        metric, total, one, four = line.split('|')
        assert metric in ('delivered', 'practiced') and int(total) > 0
        assert all(value == '' or 0 <= int(value) <= int(total) for value in (one, four))
    print("Runbook status and both economic cap checks verified, rejected UTC and milliseconds")


def main():
    pin = verify_lab()
    command, *args = sys.argv[1:]
    if command == "init":
        init(*(int(size) for size in args))
    elif command == "pool":
        pooled_slots(pin)
    elif command == "upgrade":
        upgrade(pin, *args)
    elif command == "journey":
        if args[-1] == "postgres":
            service(pin)
        from r2c_upgrade_journey import run
        run(WORK, *args)
    elif command == "policies":
        from r2c_upgrade_policies import verify
        verify(admin, production, pin, RUN, OTHER)
    elif command == "summary":
        check_report()
        with admin() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_database_size(current_database())")
            print("Final size", cur.fetchone()[0])
        from r2c_upgrade_receipts import compare
        compare(admin, WORK / "main", WORK / "round2")
    else:
        raise ValueError(command)


if __name__ == "__main__":
    main()
