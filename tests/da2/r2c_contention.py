"""Run two other bot accounts inside the real cold-start writer's lock interval."""
import asyncio
from collections import Counter
from time import perf_counter

from r2c_burst_lab import account


def holders(cur, run):
    cur.execute("""WITH k AS (SELECT hashtextextended(%s,0) AS k)
                   SELECT l.pid,l.granted,l.virtualtransaction
                   FROM pg_locks l CROSS JOIN k WHERE l.locktype='advisory'
                   AND l.mode='ExclusiveLock' AND l.objsubid=1
                   AND l.classid::bigint=(k.k>>32 & 4294967295)
                   AND l.objid::bigint=(k.k & 4294967295)""", (f'{run}/growth-ledger/',))
    return cur.fetchall()


async def contend(cold, monitor):
    import r2c_upgrade_stage as stage
    from r2c_upgrade_journey import GrowthEngine, query
    from taiko_bot.makina import service
    from taiko_bot.runtime.request_timing import RequestTrace

    reader, writer = (account(stage.WORK, i) for i in (42, 44))
    sent = Counter()
    retries = {}

    async def ask(w, key, page=''):
        def open_runtime():
            return w.fx.reader, GrowthEngine(w.path)

        async def deliver(reply, verify):
            verify()
            if page:
                assert '练习方向 · 皇冠' in reply.text
            else:
                assert reply.card
            sent[key] += 1

        start = perf_counter()
        trace = RequestTrace(platform='onebot_v11', profile='center')
        with trace.activate():
            assert await service.handle_text(w.fx.actor, 'makina ' + page, None, None, None,
                                             open_runtime=open_runtime, send_rendered=deliver, request_key=key,
                                             conversation='lab', clock=lambda: w.now)
        retries[key] = trace.counts.get('growth_lock_retries', 0)
        return round(perf_counter() - start, 3)

    jobs = [(cold, 'cold'), (reader, 'reader'), (writer, 'writer', '方向 皇冠')]
    for w, key, *_ in jobs[1:]:
        assert await ask(w, 'pre/' + key) > 0
    assert sent == {'pre/reader': 1, 'pre/writer': 1}
    monitor.autocommit = True
    with monitor.cursor() as cur:
        assert not holders(cur, stage.RUN)
        started = perf_counter()
        first = asyncio.create_task(ask(*jobs[0]))
        while not (held := holders(cur, stage.RUN)):
            assert not first.done(), await first
            await asyncio.sleep(.01)
        acquired = perf_counter()
        assert len(held) == 1 and held[0][1]
        tasks = [first, *(asyncio.create_task(ask(*job)) for job in jobs[1:])]
        waiting = 0
        while held[0] in (locks := holders(cur, stage.RUN)):
            waiting = max(waiting, sum(not granted for _, granted, _ in locks))
            await asyncio.sleep(.02)
        released = perf_counter()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        print('R2C_LOCK', round(acquired - started, 3), round(released - acquired, 3), waiting,
              'responses', results, 'ack', dict(sent), 'lock_retries', retries, flush=True)
        assert not holders(cur, stage.RUN)
    for job in jobs:
        w, key, *_ = job
        assert sent[key] == 1
        assert query(w, 'SELECT player FROM makina_visit WHERE request_key=?', key) == [(w.fx.player,)]
        await ask(*job)
        assert sent[key] == 1
        assert query(w, 'SELECT player FROM makina_visit WHERE request_key=?', key) == [(w.fx.player,)]
    print('R2C_RETRY', dict(sent), flush=True)
    assert query(writer, "SELECT player FROM activity WHERE kind='PreferencesUpdated' AND player=?",
                 writer.fx.player) == [(writer.fx.player,)]
    assert waiting == 2
    for result in results:
        if isinstance(result, BaseException):
            raise result
