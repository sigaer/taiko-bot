"""Transport holds, lost connections and recovery on a disposable PostgreSQL instance."""
import asyncio
import os
from pathlib import Path
import subprocess
from threading import Event
from time import perf_counter
from unittest.mock import patch


def leases(pool, *worlds):
    """Check the server's exact lock mode, idle state and the actual score keys."""
    import r2c_upgrade_stage as stage
    expected = {conn.get_backend_pid() for conn in pool._used.values()}
    assert len(expected) == len(worlds)
    with stage.admin() as monitor, monitor.cursor() as cur:
        cur.execute("""SELECT a.pid, a.state, a.xact_start, l.mode FROM pg_stat_activity a
                       JOIN pg_locks l USING(pid)
                       WHERE a.usename='taiko_bot' AND l.locktype='advisory' AND l.granted""")
        rows = cur.fetchall()
        assert {pid for pid, *_ in rows} == expected and len(rows) == len(worlds), rows
        assert all((state, start, mode) == ('idle', None, 'ShareLock') for _, state, start, mode in rows)
        for w in worlds:
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                        (f"score/{stage.RUN}/{w.fx.player}",))
            assert cur.fetchone() == (False,)
    return expected


def received(w, key):
    from r2c_upgrade_journey import query
    rows = query(w, "SELECT player FROM makina_visit WHERE request_key=?", key)
    assert rows in ([], [(w.fx.player,)]), rows
    return bool(rows)


async def delayed(pool, peers, ask):
    from r2c_upgrade_journey import forbid
    from taiko_bot.makina.native import NativeReadError
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    ready, resume = asyncio.Event(), asyncio.Event()
    arrivals, delivered = [], []

    def delay(i):
        async def send(verify):
            if i == 1:
                verify()  # network waits after the send fence
            arrivals.append(i)
            if len(arrivals) == 3:
                ready.set()
            await resume.wait()
            peers[i].now += 17
            if i != 1:
                verify()  # rendering waits before the send fence
            delivered.append(i)
        return send

    tasks = [asyncio.create_task(ask(w, transport=delay(i), key=f'delay/{i}')) for i, w in enumerate(peers[:3])]
    await asyncio.wait_for(ready.wait(), 10)
    before = perf_counter()
    pids = leases(pool, *peers[:3])
    assert await ask(peers[0], key='delay/0') == 0
    try:
        await ask(peers[3], key='queue/full')
    except TimeoutError:
        assert not received(peers[3], 'queue/full')
    else:
        raise AssertionError('a new request bypassed the full queue')
    revoked = peers[2].fx
    mutate_bot_binding(revoked.actor, 'remove', value=revoked.player, force_last=True, connection_factory=forbid)
    # Outlast the actual role's 15s idle-in-transaction timeout, unchanged.
    await asyncio.sleep(max(0, 16.2 - (perf_counter()-before)))
    assert leases(pool, *peers[:3]) == pids
    resume.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert results[:2] == [1, 1] and isinstance(results[2], NativeReadError), results
    assert sorted(delivered) == [0, 1]
    assert [received(w, f'delay/{i}') for i, w in enumerate(peers[:3])] == [True, True, False]
    leases(pool)
    mutate_bot_binding(revoked.actor, 'upsert', value=revoked.player, source='wahlap', connection_factory=forbid)
    assert await ask(peers[2]) == 1 and await ask(peers[3], key='queue/full') == 1
    print('R2C_DELIVERY 16.2s waits on both sides of verification, timed admission, revocation', flush=True)


def restart():
    if not __debug__:
        raise RuntimeError('Resource lab requires active namespace and cluster assertions')
    import r2c_upgrade_stage as stage
    # Restart only the self-created cluster, never an external PG service.
    pin = stage.verify_lab()
    assert pin == os.environ['TAIKO_DA2_SYSTEM_ID']
    subprocess.run(['setpriv', '--reuid=65534', '--regid=65534', '--clear-groups', '--no-new-privs',
                    Path(os.environ['R2C_TOOLS']) / 'pg_ctl', '-D', 'db', '-l', 'lab.log', '-m', 'fast',
                    '-w', 'restart'], cwd=stage.SOCKET, check=True, timeout=45, stdout=subprocess.DEVNULL)
    assert stage.verify_lab() == pin


async def disconnect(pool, peers, ask):
    import psycopg2
    import r2c_upgrade_stage as stage
    from taiko_bot.makina import service, visits
    ready, resume = asyncio.Event(), asyncio.Event()
    good, bad = peers[:2]

    async def healthy(verify):
        ready.set()
        await resume.wait()
        verify()

    waiting = asyncio.create_task(ask(good, transport=healthy, key='sibling'))
    await asyncio.wait_for(ready.wait(), 10)
    healthy_pid = leases(pool, good)
    errors = (psycopg2.InterfaceError, psycopg2.OperationalError)
    for case in ('lost', 'restart'):
        key = 'disconnect/' + case
        delivered = []

        async def failure(verify):
            if case == 'lost':
                pid, = leases(pool, good, bad) - healthy_pid
                with stage.admin() as monitor, monitor.cursor() as cur:
                    cur.execute("SELECT pg_terminate_backend(pid,3000) FROM pg_stat_activity "
                                "WHERE usename='taiko_bot' AND pid=%s", (pid,))
                    assert cur.fetchone() == (True,)
            else:
                leases(pool, bad)
                restart()
            verify()
            delivered.append(True)

        try:
            await ask(bad, transport=failure, key=key)
        except errors:
            pass
        else:
            raise AssertionError('lost score lease did not close the send fence')
        assert not delivered
        if case == 'lost':
            assert leases(pool, good) == healthy_pid
            resume.set()
            assert await waiting == 1 and received(good, 'sibling')
        leases(pool)
        bad.now += visits.LEASE + 1
        # A restarted server may leave stale idle sockets. Exercise real
        # incoming retries, never a blind resend inside the transport.
        for retry in range(pool.minconn + 1):
            try:
                assert await ask(bad, key=key) == 1
            except errors:
                continue
            break
        else:
            raise AssertionError('pool failed to rebuild')
        assert received(bad, key) and await ask(bad, key=key) == 0
        assert not service._UNSAVED
        leases(pool)
        print('R2C_DELIVERY', case, 'extra retries', retry, flush=True)


async def revoked(pool, w, ask):
    import r2c_upgrade_stage as stage
    from taiko_bot.makina.native import NativeReadError
    # Emulate invalidation even by an out-of-protocol writer ignoring the
    # shared source lock. Both committed changes must reach the send fence.
    for key, sql, value, restore, row in (
        ('catalog', "UPDATE catalog.partition SET status=%s WHERE run_id=%s AND partition_key='runtime'",
         'quarantined', 'verified', stage.RUN),
        ('score', "UPDATE da2_slim.score_source SET extra=jsonb_set(extra,'{current_present}',%s) WHERE id=%s",
         'false', 'true', w.fx.player),
    ):
        def update(state):
            with stage.admin() as db, db, db.cursor() as cur:
                cur.execute(sql, (state, row))
                assert cur.rowcount == 1

        async def send(verify):
            update(value)
            try:
                verify()
                raise AssertionError('stale release or score reached transport')
            finally:
                update(restore)

        try:
            await ask(w, transport=send, key=key)
        except NativeReadError:
            assert not received(w, key)
        else:
            raise AssertionError('lost send fence')
        leases(pool)
        assert await ask(w, key=key) == 1
    print('R2C_DELIVERY committed catalog and score invalidations observed', flush=True)


async def interrupted(pool, w, ask):
    provider = w.fx.provider
    original = provider.native_binding
    started, resume = Event(), Event()
    calls = 0

    def pause(actor):
        nonlocal calls
        binding = original(actor)
        calls += 1
        if calls == 2:  # opening verification, while the score session is borrowed
            started.set()
            assert resume.wait(5)
        return binding

    with patch.object(provider, 'native_binding', pause):
        task = asyncio.create_task(ask(w, key='worker'))
        try:
            assert await asyncio.to_thread(started.wait, 4)
            for _ in range(2):
                task.cancel()
                await asyncio.sleep(.02)
            assert not task.done() and len(pool._used) == 1, (task.done(), len(pool._used), calls)
        finally:
            resume.set()
            result, = await asyncio.gather(task, return_exceptions=True)
            assert isinstance(result, asyncio.CancelledError)
    leases(pool)
    assert not received(w, 'worker') and await ask(w, key='worker') == 1
    print('R2C_DELIVERY repeated cancellation retained the lease through worker completion', flush=True)


async def verify(pool, peers, ask):
    await interrupted(pool, peers[5], ask)
    await revoked(pool, peers[4], ask)
    await delayed(pool, peers, ask)
    await disconnect(pool, peers, ask)
