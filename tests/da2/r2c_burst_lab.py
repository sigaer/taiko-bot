"""Concurrent real service leases inside makina_r2c_resources' isolated lab only."""
import asyncio
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))


def login(role='bot', retain=3):
    if not __debug__:
        raise RuntimeError('Resource lab requires active namespace and cluster assertions')
    import r2c_upgrade_stage as stage
    stage.service(stage.verify_lab())
    os.environ['TAIKO_DA2_SERVICE'] = role
    from da2.ops import access, production
    # Same connection order as resident.ready, before importing Makina.
    pool = production.pool(retain=retain).pool
    limit, domains = access.BUDGET[role]
    assert (pool.minconn, pool.maxconn) == (retain, limit)
    for domain in domains:
        with production.acceptance(domain) as cur:
            cur.execute('SELECT 1')
    return pool


def background(role):
    pool = login(role, 1)
    from da2.ops import production
    try:
        print('ready', role, pool._pool[0].get_backend_pid(), flush=True)
        while not select.select([sys.stdin], [], [], .25)[0]:
            with production.acceptance('growth') as cur:
                cur.execute('SELECT 1')
                assert cur.fetchone() == (1,)
            assert len(pool._pool) == 1 and not pool._used
    finally:
        pool.closeall()


@contextmanager
def sibling(role):
    # The worker has its own budget. A tool using the bot login shares its
    # server-side limit, even though it has an independent client-side pool.
    with subprocess.Popen([sys.executable, '-IB', HERE, role], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as process:
        try:
            state, login_role, pid = process.stdout.readline().split()
            assert (state, login_role) == ('ready', role)
            yield int(pid)
        finally:
            process.stdin.close()
            assert process.wait(timeout=10) == 0


def account(root, number):
    import experience
    from test_native import NativeFixture
    from r2c_upgrade_journey import START, iso, forbid
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    folder = root / f'burst-{number}'
    folder.mkdir()
    actor, player = f'onebot_v11:{300000+number}', str(30000+number)
    mutate_bot_binding(actor, 'upsert', value=player, source='wahlap', connection_factory=forbid)

    def fixture(path, source):
        fx = NativeFixture(path, player=player, source=source)
        fx.actor = actor
        return fx

    with patch.object(experience, 'NativeFixture', fixture):
        w = experience.World(folder, empty=True)
    w.now = START + 1000
    w.rows = [dict(song_no=i, level=4, stage_cnt=8, clear_cnt=1, high_score=820000, best_score_rank=4,
                   full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver', update_datetime=iso(w.now-20))
              for i in range(1, 24)]
    w.publish(w.now-10)
    if number % 2:
        w.fx.offer(w.pool())
        w.deliver()
    return w


async def exercise(pool, root):
    from r2c_upgrade_journey import GrowthEngine, play, query
    from taiko_bot.makina import service
    from taiko_bot.makina.native import NativeReader
    request = peak = 0
    checkout = pool.getconn

    def tracked(*args, **kwargs):
        nonlocal peak
        conn = checkout(*args, **kwargs)
        peak = max(peak, len(pool._used))
        return conn

    pool.getconn = tracked
    peers = [account(root, i) for i in range(12)]

    async def ask(w, page='', transport=None, *, key=None):
        nonlocal request
        request += 1
        delivered = []

        async def deliver(reply, verify):
            assert reply.card and verify
            if transport:
                await transport(verify)
            else:
                verify()
            delivered.append(reply)

        f = w.fx
        reader = NativeReader(f.provider, f.userdata, f.songs, f.batches, w.path.parent)
        await service.handle_text(f.actor, 'makina ' + page, reader, GrowthEngine(w.path), None,
                                  send_rendered=deliver, request_key=key or f'burst/{request}',
                                  conversation='lab', clock=lambda: w.now)
        return len(delivered)

    def idle():
        assert not pool._used and not pool._rused and len(pool._pool) == pool.minconn
        assert not service._UNSAVED

    for w in peers:
        assert await ask(w) == 1
    commands = ('共同经历', '结算', '周计划', '个人回忆', '主页', '适用目标')
    for n in (4, 8, 12, 8, 4):
        for kind in ('warm', 'updated', 'mixed'):
            for i, w in enumerate(peers[:n]):
                if kind == 'updated' or (kind == 'mixed' and i % 3 == 0):
                    song = 1 + i % 2
                    play(w, {song: w.rows[song-1]['high_score'] + 100})
            peak = 0
            start = perf_counter()
            replies = await asyncio.gather(*(ask(w, commands[i % len(commands)] if kind == 'mixed' else '')
                                             for i, w in enumerate(peers[:n])))
            assert replies == [1] * n
            idle()
            print('R2C_BURST', n, kind, round(perf_counter()-start, 3), 'peak', peak, flush=True)

    # Two unobserved Publications per player. Six distinct clicks on
    # each account must settle all four intervening plays exactly once.
    for i, w in enumerate(peers[:2]):
        for _ in range(2):
            play(w, {1+i: w.rows[i]['high_score'] + 100})
    assert await asyncio.gather(*(ask(peers[i % 2]) for i in range(12))) == [1]*12
    idle()

    # Cancellation before admission and during a confirmed-delivery wait.
    # Retry the original ids, then require the subsequent replays to be silent.
    ready = asyncio.Event()
    waiting = []

    async def hang(verify):
        verify()
        waiting.append(True)
        if len(waiting) == 3:
            ready.set()
        await asyncio.Event().wait()

    tasks = [asyncio.create_task(ask(w, transport=hang, key=f'cancel/{i}')) for i, w in enumerate(peers[:4])]
    await asyncio.wait_for(ready.wait(), 10)
    assert len(waiting) == 3
    for task in reversed(tasks):
        task.cancel()
    assert all(isinstance(r, asyncio.CancelledError) for r in await asyncio.gather(*tasks, return_exceptions=True))
    idle()
    for expected in (1, 0):
        assert await asyncio.gather(*(ask(w, key=f'cancel/{i}') for i, w in enumerate(peers[:4]))) == [expected]*4
    idle()
    for i, w in enumerate(peers):
        assert await ask(w) == 1
        count = query(w, "SELECT COUNT(*) FROM practice_event WHERE player=? AND kind='play'", w.fx.player)
        assert count == [(w.rows[i % 2]['stage_cnt']-8,)]
        assert not query(w, "SELECT 1 FROM makina_send_intent WHERE player=?", w.fx.player)
        idle()
    print('R2C_BURST cancelled, retried, replayed, twelve accounts reconciled', flush=True)
    return peers, ask


async def run():
    pool = login()
    import r2c_upgrade_stage as stage
    from r2c_upgrade_journey import forbid
    import test_native
    sqlite3.connect = test_native._Connection = forbid
    try:
        with ExitStack() as stack:
            worker, tool = [stack.enter_context(sibling(role)) for role in ('worker', 'bot')]
            with stage.admin() as conn, conn.cursor() as cur:
                cur.execute("SELECT pid,usename FROM pg_stat_activity WHERE pid IN (%s,%s)", (worker, tool))
                assert dict(cur.fetchall()) == {worker: 'taiko_worker', tool: 'taiko_bot'}
            peers, ask = await exercise(pool, stage.WORK)
        from r2c_resource_delivery import verify
        await verify(pool, peers, ask)
    finally:
        pool.closeall()


if __name__ == '__main__':
    if sys.argv[1:] in (['worker'], ['bot']):
        background(sys.argv[1])
    else:
        raise SystemExit('Use makina_r2c_resources.py')
