"""Opt-in resource probe on a private PG16 main -> candidate upgrade with a real bot login.

DA2_PG_BIN=/path/to/pg16/bin python -IB tests/da2/makina_r2c_resources.py

Default: 261 score updates then concurrent messages and transport recovery.
Optional: --burst-only, --images-only, --extreme-only or --contention-only (100,000 synthetic facts).
"""
import asyncio
import gc
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
CATALOG = 380


def process_kib(pid='self'):
    """Count resident and private pages without moving allocator high water marks."""
    data = {}
    for row in Path(f'/proc/{pid}/smaps_rollup').read_text().splitlines():
        name, _, value = row.partition(':')
        if name in ('Rss', 'Private_Clean', 'Private_Dirty', 'Private_Hugetlb'):
            data[name] = int(value.split()[0])
    return data['Rss'], sum(value for name, value in data.items() if name.startswith('Private'))


def memory():
    gc.collect()
    assert not gc.garbage
    rss, private = process_kib()
    peak = next(int(r.split()[1]) for r in Path('/proc/self/status').read_text().splitlines()
                if r.startswith('VmHWM:'))
    return dict(rss=rss, private=private, peak=peak, fds=len(list(Path('/proc/self/fd').iterdir())),
                threads=len(list(Path('/proc/self/task').iterdir())))


def tables(monitor):
    """Physical table size includes TOAST and auxiliary forks. Index bytes use pg_indexes_size."""
    from psycopg2 import sql
    with monitor, monitor.cursor() as cur:
        cur.execute("""SELECT n.nspname,c.relname,pg_table_size(c.oid),pg_indexes_size(c.oid)
                        FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
                        WHERE n.nspname IN ('growth','da2_slim') AND c.relkind='r'
                        ORDER BY n.nspname,c.relname""")
        sizes = {}
        for schema, name, heap, indexes in cur.fetchall():
            cur.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(schema, name)))
            sizes[f'{schema}.{name}'] = [cur.fetchone()[0], heap, indexes]
    return sizes


def turnover(monitor):
    # Statistics are asynchronous. Use them only to explain physical
    # high-water marks, never as the authority for a player's row counts.
    with monitor, monitor.cursor() as cur:
        cur.execute("""SELECT schemaname || '.' || relname, n_tup_ins, n_tup_upd, n_tup_del,
                              n_dead_tup, autovacuum_count
                       FROM pg_stat_user_tables WHERE (schemaname,relname) IN (
                         ('da2_slim','chart_score'), ('growth','makina_send_intent'),
                         ('growth','practice_event'))""")
        return {key: columns for key, *columns in cur}


def sessions(monitor, pool):
    """Check both sides of the pool, including locks not visible from the client."""
    with monitor, monitor.cursor() as cur:
        cur.execute("""SELECT a.pid,a.state,a.xact_start,
                       EXISTS(SELECT FROM pg_locks l WHERE l.pid=a.pid AND l.locktype='advisory')
                       FROM pg_stat_activity a WHERE a.usename='taiko_bot'""")
        rows = cur.fetchall()
        assert all((state, start, locked) == ('idle', None, False) for _, state, start, locked in rows), rows
        assert sorted(pid for pid, *_ in rows) == sorted(c.get_backend_pid() for c in pool._pool)
        return sum(process_kib(pid)[1] for pid, *_ in rows)


async def measure():
    import r2c_upgrade_stage as stage
    from r2c_burst_lab import login
    pool = login()
    checkout = pool.getconn
    peak, opened = 0, pool.minconn
    checked = 0

    def tracked(*args, **kwargs):
        nonlocal peak, opened, checked
        opened += int(not pool._pool)
        result = checkout(*args, **kwargs)
        peak = max(peak, len(pool._used))
        checked += 1
        return result

    pool.getconn = tracked  # Serial replay. Count actual lease depth, including nested reads.
    from r2c_upgrade_journey import START, WEEK, GrowthEngine, iso, resume
    from taiko_bot.makina import progress_index, service
    from taiko_bot.runtime.player.makina import _picture
    from taiko_bot.runtime.player.render_executor import executor
    from taiko_bot.runtime.request_timing import RequestTrace

    w, _ = resume(stage.WORK / 'postgres', stage.WORK / 'postgres.json', 'candidate', 'postgres')
    w.now = START + 1500
    w.rows.extend(dict(w.rows[0], song_no=i, update_datetime=iso(START-7200))
                  for i in range(len(w.rows)+1, CATALOG+1))
    w.publish(w.now - 10)
    request = renders = 0

    def check_returned():
        assert not pool._used and not pool._rused and len(pool._pool) == pool.minconn
        assert all(c.get_transaction_status() == stage.extensions.TRANSACTION_STATUS_IDLE for c in pool._pool)
        assert not service._UNSAVED

    def point(name):
        check_returned()
        result = dict(label=name, requests=request, images=renders, peak_pool=peak, opened=opened,
                      leases=checked, **memory())
        assert not service._ACTOR_LOCKS and not service._PLAYER_LOCKS
        result['db_private'] = sessions(monitor, pool)
        sizes = tables(monitor)
        assert sizes['da2_slim.chart_score'][0] == CATALOG
        result['turnover'] = turnover(monitor)
        print('R2C_RESOURCES', json.dumps(dict(**result, tables=sizes)), flush=True)
        return {name: n for name, (n, _, _) in sizes.items()}

    async def visit(image=False):
        nonlocal request, renders
        request += 1
        approved = 0

        async def deliver(reply, verify):
            nonlocal approved, renders
            assert reply.card
            if image:
                data = await _picture(reply, '/no-assets', trace)
                assert data.getbuffer().nbytes > 10000
                renders += 1
            verify()
            approved += 1

        trace = RequestTrace(platform='onebot_v11', profile='center')
        with trace.activate():
            await service.handle_text(w.fx.actor, 'makina', w.fx.reader, GrowthEngine(w.path), None,
                                      send_rendered=deliver,
                                      request_key=f'resources/{request}', conversation='lab', clock=lambda: w.now)
        assert approved == 1 and trace.counts['grant_verifications'] >= 7
        check_returned()

    async def repeat(prefix):
        # No new Publication, no extra play. One visit receipt per distinct inbound ID.
        prior = point(prefix)
        idle = {c.get_backend_pid() for c in pool._pool}
        previous_opens = opened
        for n in range(1, 4):
            for i in range(32):
                await visit(i % 4 == 0)
            fresh = point(f'{prefix}+{n*32}')
            assert opened == previous_opens and idle == {c.get_backend_pid() for c in pool._pool}
            assert fresh['growth.makina_visit'] == prior['growth.makina_visit'] + 32
            changed = {key for key in fresh if fresh[key] != prior[key]}
            assert changed <= {'growth.makina_visit', 'growth.makina_visit_event'}, changed
            prior = fresh

    def check_history(weeks):
        with w.engine.ledger.snapshot() as tx:
            assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
            active = dict(tx.execute("SELECT kind,count(*) FROM practice_event WHERE player=? AND reward_week>=? "
                                     "GROUP BY kind", (w.fx.player, START)))
            assert active == {'play': weeks*14, 'growth-pb': (weeks+1)//2*14}, active
            rows = tx.execute("SELECT count(*),count(slot),sum(growth) FROM weekly_reward_opportunity "
                              "WHERE player=? AND week>=? GROUP BY week", (w.fx.player, START)).fetchall()
            assert len(rows) == weeks and all(tuple(r) == (14, 12, 100) for r in rows)
            assert not tx.execute('SELECT 1 FROM makina_send_intent WHERE player=?', (w.fx.player,)).fetchone()

    with stage.admin() as monitor:
        try:
            opening = point('baseline')
            await visit()
            first = point('first')
            assert first['growth.practice_event'] == opening['growth.practice_event']
            await repeat('early')
            for week in range(261):
                w.now = START + week*WEEK + 3*86400
                for row in w.rows[-14:]:
                    row.update(stage_cnt=row['stage_cnt']+1, clear_cnt=row['clear_cnt']+1,
                               high_score=row['high_score']+100*int(week%2 == 0), update_datetime=iso(w.now-20))
                w.publish(w.now-5)
                await visit()
                if week+1 in (52, 156, 261):
                    point(f'weeks-{week+1}')
                    check_history(week+1)
            await repeat('late')
            check_history(261)
            final = point('done')
            assert final['growth.makina_visit'] - opening['growth.makina_visit'] == request
        finally:
            pool.closeall()
            await executor.shutdown()


def disconnected():
    import r2c_upgrade_stage as stage
    with stage.admin() as monitor:
        # Closing the client sends FIN. Wait for the server to observe it,
        # refreshing the PG activity snapshot in each transaction.
        for _ in range(100):
            with monitor, monitor.cursor() as cur:
                cur.execute("SELECT count(*) FROM pg_stat_activity WHERE usename IN ('taiko_bot','taiko_worker')")
                if cur.fetchone() == (0,):
                    return
            time.sleep(.02)
        raise AssertionError('sessions still open after all pools closed')


def run(jobs):
    import r2c_upgrade as lab
    lab.isolate()
    sys.path.insert(0, str(lab.ROOT))
    from taiko_bot.makina.release_calendar import ANCHOR
    with lab.cluster() as (work, pg, tools):
        old = work / 'main'
        lab.export_main(old, lab.MAIN)
        env = lab.environment(work, pg, tools, ANCHOR)
        size = CATALOG if 'sample' in jobs else 50
        lab.run(sys.executable, '-IB', lab.STAGE, 'init', str(size), cwd=old, env=env)
        lab.run(sys.executable, '-IB', lab.STAGE, 'journey', 'baseline', 'postgres', cwd=old, env=env)
        lab.run(sys.executable, '-IB', lab.STAGE, 'upgrade', 'candidate', cwd=lab.ROOT, env=env)
        for job in jobs:
            subprocess.run([sys.executable, '-IB', HERE, job], cwd=lab.ROOT, env=env, check=True, timeout=900)
    print('PASS. Private cluster, exports, synthetic accounts and service credentials removed.')


if __name__ == '__main__':
    options = {f'--{job}-only': job for job in ('burst', 'images', 'extreme', 'contention')}
    if sys.argv[1:] == ['sample']:
        asyncio.run(measure())
        disconnected()
    elif sys.argv[1:] == ['burst']:
        from r2c_burst_lab import run as burst
        asyncio.run(burst())
        disconnected()
    elif sys.argv[1:] in (['images'], ['extreme'], ['contention']):
        from r2c_resource_load import exercise
        asyncio.run(exercise(sys.argv[1], memory, tables))
        disconnected()
    elif not sys.argv[1:]:
        run(['sample', 'burst'])
    elif len(sys.argv) == 2 and sys.argv[1] in options:
        run([options[sys.argv[1]]])
    else:
        raise SystemExit('No database options are accepted')
