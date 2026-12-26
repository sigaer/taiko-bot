"""Check fresh login dependencies of the 5 -> 11 migration in a scratch PG16.

Run as a script to use the r2c_upgrade driver's isolated database.
Pytest alone checks the static pins against the two canonical sources.
"""
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PREVIOUS = '5bddd62363ca3ea8ccbce488078e1aa2585d2a0a'
READERS = ('bot', 'worker', 'timer')
SYSTEM = ROOT / 'da2/sql/contracts_006.sql'
RUN_SCOPE = ROOT / 'maintenance/da2/production/run_scope.sql'


def test_identifiers_match_canonical_function_bodies():
    with patch.object(sys, 'path', [str(ROOT), *sys.path]):
        from da2.ops import growth_permissions as permissions
    for path, expected in ((SYSTEM, permissions.SYSTEM_ID), (RUN_SCOPE, permissions.SCOPE)):
        assert sha256(path.read_bytes().split(b'$$')[1]).hexdigest() == expected


def _module(name, path):
    spec = importlib.util.spec_from_file_location('da2.ops.' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fresh(stage, runtime, login):
    """Run the production validation on a fresh SCRAM session, with no cached grants."""
    import psycopg2
    from da2.ops.access import Pool

    os.environ['TAIKO_DA2_SERVICE'] = login
    try:
        pool = Pool(login, 1, host=str(stage.SOCKET), port=stage.PORT, dbname=stage.DB,
                    passfile=str(stage.WORK / 'no-passfile'))
    except psycopg2.OperationalError as exc:
        assert 'password authentication failed' in str(exc)
        return 'login'
    try:
        with pool.lease('growth') as cur:
            runtime.validate(cur, 'growth')
        return 'ok'
    except psycopg2.Error as exc:
        return exc.pgcode
    except ValueError as exc:
        assert 'unexpected service identity' in str(exc)
        return 'identity'
    finally:
        pool.pool.closeall()


def _faults():
    """Committed, reversible defects, including two that affect only one login."""
    fn = 'da2_endpoint.system_id'
    ddl = SYSTEM.read_text().split('CREATE FUNCTION ')[1].split('REVOKE ALL')[0]
    yield (f'REVOKE EXECUTE ON FUNCTION {fn}() FROM da2_growth_app',
           f'GRANT EXECUTE ON FUNCTION {fn}() TO da2_growth_app', ('42501',) * 3)
    yield (f"""CREATE OR REPLACE FUNCTION {fn}() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
               SET search_path = pg_catalog AS $$ SELECT 'other'::text $$""",
           'CREATE OR REPLACE FUNCTION ' + ddl, ('identity',) * 3)
    yield (f"""CREATE FUNCTION {fn}(integer DEFAULT 0) RETURNS text LANGUAGE sql AS $$SELECT 'other'::text$$""",
           f'DROP FUNCTION {fn}(integer)', ('42725',) * 3)
    yield ("ALTER ROLE taiko_bot VALID UNTIL '2020-01-01 00:00:00+00'",
           "ALTER ROLE taiko_bot VALID UNTIL 'infinity'", ('login', 'ok', 'ok'))
    grants = 'da2_endpoint.business_grant'
    yield (f"""ALTER TABLE {grants} DROP CONSTRAINT business_grant_pkey;
               INSERT INTO {grants}(login,run_id) SELECT login,run_id FROM {grants} WHERE login='taiko_bot'""",
           f"""DELETE FROM {grants} WHERE ctid=(SELECT ctid FROM {grants} WHERE login='taiko_bot' LIMIT 1);
               ALTER TABLE {grants} ADD PRIMARY KEY(login)""", ('21000', 'ok', 'ok'))
    yield (f'ALTER TABLE {grants} ALTER COLUMN run_id TYPE varchar USING run_id::text',
           f'ALTER TABLE {grants} ALTER COLUMN run_id TYPE uuid USING run_id::uuid', ('42804',) * 3)


def _probe(stage, migration, previous, runtime, pin, version):
    from pytest import raises

    def cli(flag):
        return stage.cli(migration, pin, flag)

    healthy = cli('--dry-run')
    assert healthy['before'] == healthy['after'] == version and healthy['target'] == 11
    normal = ('ok',) * 3
    assert tuple(_fresh(stage, runtime, role) for role in READERS) == normal
    with stage.admin() as conn:
        for count, (fault, restore, expected) in enumerate(_faults(), 1):
            with conn, conn.cursor() as cur:
                cur.execute(fault)
            try:
                # Same CLI and database with just the pre-fix endpoint gate.
                with patch.object(migration, 'verify_endpoint', previous.verify_endpoint):
                    assert cli('--dry-run') == healthy
                assert tuple(_fresh(stage, runtime, role) for role in READERS) == expected
                for flag in ('--dry-run', '--apply'):
                    with raises(ValueError, match='endpoint privileges|service privileges|business grants'):
                        cli(flag)
            finally:
                with conn, conn.cursor() as cur:
                    cur.execute(restore)
            assert cli('--dry-run') == healthy
            assert tuple(_fresh(stage, runtime, role) for role in READERS) == normal
        # These faults need not block every login immediately. Roll them
        # back with the failed preflight, keeping synthetic credentials intact.
        for other, fault in enumerate((
            'ALTER ROLE taiko_timer PASSWORD NULL',
            'ALTER TABLE da2_endpoint.business_grant SET UNLOGGED',
            'GRANT EXECUTE ON FUNCTION da2_endpoint.system_id() TO PUBLIC',
            'GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_growth_app WITH GRANT OPTION',
        ), 1):
            with conn.cursor() as cur:
                cur.execute(fault)
            with raises(ValueError, match='endpoint privileges|service privileges|business grants'):
                migration.upgrade(conn, pin, stage.RUN, apply=True)
            assert cli('--dry-run') == healthy
        # An overload which actually requires an argument is unambiguous.
        with conn.cursor() as cur:
            cur.execute("""CREATE FUNCTION da2_endpoint.system_id(integer) RETURNS text LANGUAGE sql
                           AS $$SELECT 'another function'::text$$""")
            migration.verify_endpoint(cur, stage.RUN)
        conn.rollback()
    assert count == 6 and other == 4
    print('growth', version, count, 'fresh-session faults,', other, 'transactional faults, repaired', flush=True)


def main():
    sys.path.insert(0, str(HERE))
    import r2c_upgrade as lab
    lab.isolate()
    with lab.cluster() as (work, pg, tools):
        env = lab.environment(work, pg, tools, 0)
        old = work / 'main'
        lab.export_main(old, lab.MAIN)
        lab.run(sys.executable, '-IB', lab.STAGE, 'init', env=env, cwd=old)
        path = work / 'previous_permissions.py'
        with path.open('wb') as stream:
            lab.run('git', 'show', f'{PREVIOUS}:da2/ops/growth_permissions.py', cwd=ROOT, stdout=stream)
        with patch.dict(os.environ, env, clear=True):
            import r2c_upgrade_stage as stage
            pin = stage.verify_lab()
            stage.service(pin)
            from da2.ops import growth_upgrade as migration
            migration.DATA = str(stage.SOCKET / 'db')
            previous = _module('previous_permissions', path)
            installed = _module('prior_production', old / 'da2/ops/production.py')
            installed.SOCKET, installed.PORT = str(stage.SOCKET), stage.PORT
            installed.DATABASE, installed.CLUSTER = stage.DB, stage.CLUSTER
            _probe(stage, migration, previous, installed, pin, 5)
            assert stage.cli(migration, pin, '--apply')['advanced'] == 2
            _probe(stage, migration, previous, stage.production, pin, 11)
            assert stage.cli(migration, pin, '--apply')['advanced'] == 0
    assert not work.exists() and not Path(pg).exists()
    print('PASS. Temporary cluster, logins and old sources removed.')


if __name__ == '__main__':
    main()
