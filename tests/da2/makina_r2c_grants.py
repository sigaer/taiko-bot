"""Compare the previous and batched role checks against the same disposable PG16.

DA2_PG_BIN=/path/to/pg16/bin python -IB tests/da2/makina_r2c_grants.py
"""
from contextlib import contextmanager
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = 'd9665606ff21b666c1b12f9c4076a334a1fe995f'


def _close(production):
    if production._pool:
        production._pool.pool.closeall()
    production._pool = production._identity = None


def _clean(production):
    from psycopg2.extensions import TRANSACTION_STATUS_IDLE
    pool = production.pool().pool
    assert not pool._used
    for conn in pool._pool:
        assert conn.get_transaction_status() == TRANSACTION_STATUS_IDLE
        with conn, conn.cursor() as cur:
            cur.execute("""SELECT current_user=session_user, NULLIF(current_setting('taiko.run_id',true),'') IS NULL,
                           current_setting('search_path'), NOT EXISTS (SELECT FROM pg_locks WHERE
                           pid=pg_backend_pid() AND locktype='advisory')""")
            assert cur.fetchone() == (True, True, 'pg_catalog', True)


def _identity(cur, domain, *, write=False, trial=False):
    cur.execute("""SELECT current_user,session_user,current_setting('taiko.run_id'),
                   current_setting('transaction_isolation'),current_setting('transaction_read_only'),
                   current_setting('search_path')""")
    assert cur.fetchone() == (
        'da2_' + domain + '_app', 'taiko_' + os.environ['TAIKO_DA2_SERVICE'], os.environ['R2C_RUN'],
        'read committed' if write else 'repeatable read', 'off' if write or trial else 'on',
        'pg_catalog, ' + domain)


def _services(stage, pin):
    from psycopg2 import extensions
    from pytest import raises
    from da2 import db, runtime
    from da2.ops import access, production

    start = getattr(production, 'activated', db.transaction)
    for service in ('bot', 'worker', 'timer', 'sync'):
        stage.service(pin)
        os.environ['TAIKO_DA2_SERVICE'] = service
        if service == 'sync':
            os.environ['TAIKO_VIEWER_ACCOUNT_WORKER'] = '1'
        production.pool(retain=3 if service == 'bot' else 1)
        with raises(ValueError, match='domain forbidden'), runtime.session('identity', readonly=True):
            raise AssertionError('identity access')
        for domain in access.BUDGET[service][1]:
            for write in (False, True):
                with runtime.session(domain, readonly=not write) as cur:
                    _identity(cur, domain, write=write)
            with production._lease(domain, trial=True) as cur:
                _identity(cur, domain, trial=True)
            with runtime.dedicated(domain) as conn:
                assert conn.get_transaction_status() == extensions.TRANSACTION_STATUS_IDLE
                with raises(ValueError, match='unknown domain'), start(conn, 'invalid'):
                    raise AssertionError('unknown domain')
                with raises(ValueError, match='idle'), db.transaction(conn, domain, role='owner'):
                    raise AssertionError('owner role')
                # Explicit role activation is also used outside Makina, e.g. by proxy bindings.
                for write in (False, True):
                    with db.transaction(conn, domain) as cur:
                        production.validate(cur, domain, write=write)
                        _identity(cur, domain, write=write)
                        with raises(ValueError, match='idle'), start(conn, domain):
                            raise AssertionError('nested transaction')
                        assert conn.get_transaction_status() == extensions.TRANSACTION_STATUS_INTRANS
            _clean(production)
        print('SERVICE', service, len(access.BUDGET[service][1]), 'OK', flush=True)
        _close(production)
    os.environ.pop('TAIKO_VIEWER_ACCOUNT_WORKER')
    stage.service(pin)
    production.pool(retain=3)


@contextmanager
def _change(stage, before, after):
    def apply(sql, params=()):
        with stage.admin() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            conn.commit()

    apply(*before)
    try:
        yield
    finally:
        apply(*after)


def _faults(stage):
    from psycopg2.errors import InsufficientPrivilege
    from pytest import raises
    from da2 import runtime
    from da2.ops import production

    def allowed(domain):
        for write in (False, True):
            with runtime.session(domain, readonly=not write) as cur:
                _identity(cur, domain, write=write)
        _clean(production)

    def fault(name, domain, before, after, error=ValueError):
        allowed(domain)
        with _change(stage, before, after):
            for reconnect in (False, True):
                if reconnect:
                    _close(production)
                    production.pool(retain=3)
                for readonly in (True, False):
                    with raises(error) as denied, runtime.session(domain, readonly=readonly):
                        raise AssertionError('unexpected authorization')
                    if error is ValueError:
                        assert str(denied.value) == 'inactive or partial run'
                    else:
                        assert denied.value.pgcode == '42501'
                _clean(production)
        allowed(domain)
        print('FAULT', name, 'denied warm and fresh, recovered', flush=True)

    run = (stage.RUN,)
    fault('role', 'growth', ('REVOKE da2_growth_app FROM taiko_bot',),
          ('GRANT da2_growth_app TO taiko_bot WITH INHERIT FALSE, SET TRUE',), InsufficientPrivilege)
    fault('execute', 'growth', ('REVOKE EXECUTE ON FUNCTION da2_endpoint.authorized_run() FROM da2_growth_app',),
          ('GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_growth_app',), InsufficientPrivilege)
    fault('business', 'growth', ("DELETE FROM da2_endpoint.business_grant WHERE login='taiko_bot'",),
          ("INSERT INTO da2_endpoint.business_grant(login,run_id) VALUES('taiko_bot',%s)", run))
    replace = "UPDATE da2_endpoint.business_grant SET run_id=%s WHERE login='taiko_bot'"
    fault('run', 'growth', (replace, (stage.OTHER,)), (replace, run))
    fault('schema', 'growth', ('UPDATE growth.migration_run SET schema_version=5 WHERE run_id=%s', run),
          ('UPDATE growth.migration_run SET schema_version=11 WHERE run_id=%s', run))
    for domain in ('principal', 'catalog', 'growth', 'score'):
        edit = f"UPDATE {domain}.partition SET status=%s WHERE run_id=%s AND partition_key='runtime'"
        fault('partition-' + domain, domain, (edit, ('quarantined', *run)), (edit, ('verified', *run)))
    bad = ("""INSERT INTO principal.partition(run_id,partition_key,expected_count,expected_hash,status)
              VALUES(%s,'qa.bad',1,'x','loading')""", run)
    good = ("DELETE FROM principal.partition WHERE run_id=%s AND partition_key='qa.bad'", run)
    fault('principal-other', 'principal', bad, good)
    with runtime.reading('principal') as held, _change(stage, bad, good):
        with runtime.session('principal', readonly=True) as caller:
            assert caller is held
        with raises(ValueError, match='inactive'), runtime.current(), runtime.session('principal', readonly=True):
            raise AssertionError('stale authorization snapshot')
    _clean(production)


def _recovery(stage):
    from da2 import runtime
    from da2.ops import access, production
    from psycopg2 import InterfaceError, OperationalError

    with runtime.dedicated('score') as conn:
        with conn, conn.cursor() as cur:
            cur.execute('SELECT pg_advisory_lock_shared(209459)')
        pid = conn.get_backend_pid()
    _clean(production)
    with stage.admin() as operator, operator.cursor() as cur:
        cur.execute('SELECT pg_terminate_backend(%s,5000)', (pid,))
        assert cur.fetchone() == (True,)
    try:
        with runtime.session('score', readonly=True) as cur:
            _identity(cur, 'score')
    except (InterfaceError, OperationalError) as error:
        # The pool may hand out the dead socket once.
        assert error.pgcode in (None, '57P01', '08006')
    with runtime.session('score', readonly=True) as cur:
        _identity(cur, 'score')
    _clean(production)
    _close(production)
    os.environ.pop('TAIKO_DA2_SYSTEM_ID')
    os.environ['TAIKO_DA2_MODE'] = 'acceptance'
    for domain in access.BUDGET['bot'][1]:
        with runtime.session(domain, readonly=True) as cur:
            _identity(cur, domain)
    _clean(production)
    print('Dedicated lock, reconnect and acceptance OK', flush=True)


def _probe():
    import r2c_upgrade_stage as stage
    pin = stage.verify_lab()
    from da2.ops import production

    try:
        _services(stage, pin)
        _faults(stage)
        _recovery(stage)
    finally:
        _close(production)
    with stage.admin() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_stat_activity WHERE usename LIKE 'taiko_%' AND usename!='taiko_db_admin'")
        assert cur.fetchone() == (0,)


def run():
    import r2c_upgrade as lab
    lab.isolate()
    sys.path.insert(0, str(lab.ROOT))
    from taiko_bot.makina.release_calendar import ANCHOR
    with lab.cluster() as (work, pg, tools):
        old, before = work / 'main', work / 'before'
        lab.export_main(old, lab.MAIN)
        lab.export_main(before, PREVIOUS)
        env = lab.environment(work, pg, tools, ANCHOR)
        lab.run(sys.executable, '-IB', lab.STAGE, 'init', cwd=old, env=env)
        lab.run(sys.executable, '-IB', lab.STAGE, 'journey', 'baseline', 'postgres', cwd=old, env=env)
        lab.run(sys.executable, '-IB', lab.STAGE, 'upgrade', 'candidate', cwd=lab.ROOT, env=env)
        for source in (before, lab.ROOT):
            print('Comparing', 'before' if source == before else 'candidate', flush=True)
            lab.run(sys.executable, '-IB', Path(__file__).resolve(), 'probe', cwd=source, env=env)
    print('PASS. Private cluster, exports and login credentials removed.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('enabled assertions required')
    sys.path.insert(0, str(HERE))
    if sys.argv[1:] == ['probe']:
        _probe()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('No database options are accepted')
