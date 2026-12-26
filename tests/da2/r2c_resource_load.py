"""Optional image concurrency and extreme-history cases in the private resource lab."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from statistics import median
import threading
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from r2c_burst_lab import account, login


async def images(pool, memory):
    from nonebot.adapters.onebot.v11 import Message, PrivateMessageEvent
    import r2c_upgrade_stage as stage
    from taiko_bot.runtime.player import makina
    from taiko_bot.runtime.player.render_executor import executor

    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=8))
    peers = [account(stage.WORK, i) for i in range(12)]
    threads = set()
    original = makina.render_text_image
    frames = 0

    def draw(*args):
        threads.add(threading.get_ident())
        return original(*args)

    async def send(matcher, event, card, **options):
        await matcher.send(card)

    async def accept(frame):
        nonlocal frames
        assert frame.getbuffer().nbytes > 10000
        frames += 1

    async def ask(w, key):
        user = int(w.fx.actor.split(':')[1])
        event = PrivateMessageEvent(time=w.now, self_id=1, post_type='message', user_id=user, message_type='private',
                                    sub_type='friend', message=Message('makina'), message_id=key,
                                    raw_message='makina', font=0, sender={'user_id': user})

        async def deliver(reply, verify):
            sent = await makina.send_verified(SimpleNamespace(_finish_image_reply=send), SimpleNamespace(send=accept),
                                              event, reply.text, verify, controls=reply.controls, image=True, reply=reply)
            assert sent == 'image'

        await makina.handle_text(w.fx.actor, 'makina', w.fx.reader, makina.GrowthEngine(w.path), None,
                                 send_rendered=deliver, request_key=f'image/{w.fx.player}/{key}',
                                 conversation='lab', clock=lambda: w.now)

    try:
        print('R2C_IMAGE baseline', memory(), flush=True)
        with patch.object(makina, 'render_text_image', draw):
            for k in range(8):
                if k == 3:
                    # Simulate unrelated operations growing the shared default
                    # executor, without sending them through any real service.
                    barrier = threading.Barrier(8)
                    await asyncio.gather(*(asyncio.to_thread(barrier.wait, 10) for _ in range(8)))
                start = perf_counter()
                await asyncio.gather(*(ask(w, k+1) for w in peers))
                print('R2C_IMAGE', k+1, frames, len(threads), round(perf_counter()-start, 3), memory(), flush=True)
                assert not pool._used and frames == 12*(k+1)
        assert len(threads) <= executor.workers
    finally:
        await executor.shutdown()


async def observe(conn, peaks):
    with conn.cursor() as cur:
        while True:
            cur.execute("""SELECT CASE WHEN EXISTS (
                             SELECT FROM pg_locks l WHERE l.pid=a.pid AND l.locktype='advisory'
                             AND l.mode='ShareLock'
                           ) THEN 'score' ELSE 'other' END,
                           EXTRACT(epoch FROM clock_timestamp()-a.state_change)
                           FROM pg_stat_activity a
                           WHERE a.usename='taiko_bot' AND a.state='idle in transaction'""")
            for kind, seconds in cur:
                peaks[kind] = max(float(seconds), peaks.get(kind, 0))
            await asyncio.sleep(.04)


async def extreme(pool, memory, tables, *, contention=False):
    import r2c_upgrade_stage as stage
    from makina_r2c_single import _seed
    from r2c_upgrade_journey import GrowthEngine, play, query
    from taiko_bot.makina import service
    from taiko_bot.runtime.request_timing import RequestTrace
    w = account(stage.WORK, 40)
    with stage.admin() as conn:
        # The main rehearsal has already written explicit IDs under the
        # growth lock. Start the lab's bulk-loader sequence after those rows.
        with conn, conn.cursor() as cur:
            cur.execute("SELECT setval(pg_get_serial_sequence('growth.practice_event','id'),max(id)) "
                        "FROM growth.practice_event")
            assert cur.fetchone()[0] > 0
        plays = _seed(w, conn, stage.RUN, 100000)
        sizes = tables(conn)
        print('R2C_ARCHIVE', memory(), sizes['growth.practice_event'], sizes['da2_slim.score_snapshot'], flush=True)
        if contention:
            from r2c_contention import contend
            await contend(w, conn)
            assert query(w, "SELECT count(*) FROM practice_event WHERE player=? AND kind='play'",
                         w.fx.player) == [(plays,)]
            return

        async def ask(key):
            sent = []

            async def deliver(reply, verify):
                assert reply.card
                verify()
                sent.append(True)

            trace = RequestTrace(platform='onebot_v11', profile='center')
            start = perf_counter()
            with trace.activate():
                await service.handle_text(w.fx.actor, 'makina', w.fx.reader, GrowthEngine(w.path), None,
                                          send_rendered=deliver, request_key=f'cold/{key}',
                                          conversation='lab', clock=lambda: w.now)
            elapsed = perf_counter()-start
            assert sent == [True] and not pool._used
            return elapsed

        peaks = {}
        conn.autocommit = True
        observer = asyncio.create_task(observe(conn, peaks))
        try:
            cold = await ask('first')
        finally:
            observer.cancel()
            result, = await asyncio.gather(observer, return_exceptions=True)
            assert isinstance(result, asyncio.CancelledError)
        print('R2C_COLD', cold, peaks, memory(), flush=True)
        warm = [await ask(f'warm-{i}') for i in range(5)]
        print('R2C_WARM', median(warm), memory(), flush=True)
        for i in range(3):
            play(w, {1: w.rows[0]['high_score']+10})
            elapsed = await ask(f'new-{i}')
            assert query(w, "SELECT count(*) FROM practice_event WHERE player=? AND kind='play'",
                         w.fx.player) == [(plays+i+1,)]
            print('R2C_NEXT', i, elapsed, memory(), flush=True)


async def exercise(case, memory, tables):
    pool = login()
    try:
        from taiko_bot.makina import service
        if case == 'images':
            await images(pool, memory)
        else:
            assert case in ('extreme', 'contention')
            await extreme(pool, memory, tables, contention=case == 'contention')
        assert not pool._used and not service._UNSAVED
    finally:
        pool.closeall()
