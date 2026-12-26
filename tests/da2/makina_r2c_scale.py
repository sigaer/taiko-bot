"""Opt-in benchmark. Real growth and SLIM writes on the private lab cluster only."""
import asyncio
from collections import Counter
from contextlib import contextmanager
import json
import os
from statistics import median
import sys
from time import perf_counter
import tracemalloc

import pytest
from makina_r2_benchmark import _Pool
from test_growth_postgres import db, world  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts")


@contextmanager
def meter(monkeypatch, totals):
    """Time libpq calls and creation of physical sessions without recording SQL or parameters."""
    import psycopg2
    from psycopg2.extensions import cursor
    from da2 import db as lab
    plans = set()

    def explain(connection, query, label):
        # Only synthetic read-only probes, in the same role and snapshot.
        # Never export SQL or parameter values.
        if label in plans or not query.strip().upper().startswith((b'SELECT', b'WITH')):
            return
        plans.add(label)
        with connection.cursor(cursor_factory=cursor) as inspector:
            inspector.execute(b'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + query)
            data = inspector.fetchone()[0][0]
        def cost(node):
            n = node['Actual Loops']
            name = node.get('Index Name') or node.get('Relation Name')
            if name:
                yield (name, node['Node Type'], node['Plan Rows'], n, node['Actual Rows'],
                       node.get('Rows Removed by Filter', 0), node.get('Shared Hit Blocks', 0))
            for child in node.get('Plans', ()):
                yield from cost(child)
        print('R2C_PLAN', label, data['Execution Time'], list(cost(data['Plan'])), flush=True)

    class Timed(cursor):
        def execute(self, *args, **kwargs):
            start = perf_counter()
            try:
                return super().execute(*args, **kwargs)
            finally:
                totals['queries'] += 1
                elapsed = (perf_counter() - start) * 1000
                totals['sql_ms'] += elapsed
                if elapsed > 2:
                    call = sys._getframe(1)
                    if call.f_globals.get('__name__') == 'da2.growth':
                        call = call.f_back
                    label = call.f_code.co_name + '@' + str(call.f_lineno)
                    totals['slow.' + label] += elapsed
                    if (os.getenv('R2C_PLANS') and totals['queries'] and
                            call.f_code.co_name in ('news', 'context', 'new_plays', 'award_weeks', '_prior_groups',
                                                    'latest', 'records', '_anchors', '_batch_ids', '_published',
                                                    'related', 'for_receipt') and totals.get('padded')):
                        explain(self.connection, self.query, label)

    connect = psycopg2.connect
    transaction = lab.transaction

    def opened(*args, **kwargs):
        start = perf_counter()
        result = connect(*args, cursor_factory=Timed, **kwargs)
        totals['connect_ms'] += (perf_counter() - start) * 1000
        totals['connections'] += 1
        return result

    @contextmanager
    def measured(conn, domain, *args, **kwargs):
        start = perf_counter()
        totals['transactions'] += 1
        with transaction(conn, domain, *args, **kwargs) as cur:
            yield cur
        totals[domain + '_ms'] += (perf_counter() - start) * 1000

    with monkeypatch.context() as patch:
        patch.setattr(psycopg2, 'connect', opened)
        patch.setattr(lab, 'transaction', measured)
        yield


def _median(samples):
    return {key: round(median(item[key] for item in samples), 2) for key in sorted(set().union(*samples))}


@pytest.mark.parametrize('size', [50, 380, 1500])
def test_scale(world, db, monkeypatch, size):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import progress_index, service
    from taiko_bot.makina.presentation.image import available_font, render_text_image
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.runtime.request_timing import RequestTrace

    w = world(catalog_size=size)
    conn, run_id = db
    w.now = ANCHOR + 500
    iterations = int(os.getenv('R2C_LOOPS', '5'))
    padding = int(os.getenv('R2C_PAD', '0'))
    plan_at = 100 if os.getenv('R2C_PLANS') == '100' else 10
    source = w.rows[0]
    w.rows.extend(dict(source, song_no=i, update_datetime=iso(w.now-200)) for i in range(len(w.rows)+1, size+1))
    w.publish(w.now-5)
    pool, totals, sequence = _Pool(monkeypatch), Counter(), 0
    font = available_font('/unused')

    async def invoke(png=False):
        nonlocal sequence
        sequence += 1
        responses = []

        async def send(reply, verify):
            if png:
                result = await asyncio.to_thread(render_text_image, reply, font)
                totals['image_bytes'] = result.getbuffer().nbytes
            verify()
            responses.append(reply)

        trace = RequestTrace(platform='onebot_v11', profile='center')
        started = perf_counter()
        with trace.activate():
            await service.handle_text(w.fx.actor, 'makina', w.fx.reader, w.engine, None, send_rendered=send,
                                      clock=lambda: w.now, request_key=f'bench/{sequence}', conversation='lab')
        totals['ms'] = 1000 * (perf_counter() - started)
        assert len(responses) == 1 and responses[0].card
        for span in trace.spans:
            totals[span['name']] += span['duration_ms']
        totals.update(trace.counts)
        return totals.copy()

    def publish(n):
        w.now += 180
        for row in w.rows[-n:]:
            row.update(stage_cnt=row['stage_cnt']+1, clear_cnt=row['clear_cnt']+1,
                       high_score=row['high_score']+100, update_datetime=iso(w.now-10))
        stamp = perf_counter()
        w.publish(w.now-2)
        return 1000 * (perf_counter() - stamp)

    def log(event, batch):
        print('R2C_SCALE', size, event, len(batch), json.dumps(_median(batch)), flush=True)

    async def profile():
        """Measure interpreter hot spots separately from the end-to-end stopwatch."""
        import cProfile
        import pstats
        from makina_r2_benchmark import _inline
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, 'to_thread', _inline)
            if hasattr(service, '_worker'):
                patch.setattr(service, '_worker', _inline)
            change_count = int(os.getenv('R2C_PROFILE_CHANGES', '1'))
            assert 1 <= change_count <= size - 22
            for changed in (False, True):
                instrument = cProfile.Profile()
                for _ in range(4):
                    if changed:
                        publish(change_count)
                    instrument.enable()
                    await invoke()
                    instrument.disable()
                print('R2C_PROFILE', size, f'change-{change_count}' if changed else 'warm')
                for order in ('tottime', 'cumtime'):
                    pstats.Stats(instrument).strip_dirs().sort_stats(order).print_stats(44)

    async def run():
        with meter(monkeypatch, totals), pool.active():
            log('first', [await invoke()])
            with w.fx.reader.grant(w.fx.actor) as grant:
                assert len(grant.current['songs']) == size and len(grant.eligible) == size
            if os.getenv("R2C_PROFILE"):
                return await profile()
            if padding:
                from test_makina_r2_cost import _pad
                from taiko_bot.makina.reward_weeks import WEEK
                _pad(conn, run_id, padding, ANCHOR - 4 * WEEK)
                # Include a real new Publication so the missing prefix
                # must be indexed before measuring subsequent updates.
                w.now += 120
                w.publish(w.now - 10)
                totals.clear()
                log('index-' + str(padding), [await invoke()])
                with w.engine.ledger.snapshot() as tx:
                    assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
            plays = 0
            for n in (1, 10, 100):
                if size < n + 22:
                    continue
                samples = []
                for _ in range(iterations):
                    publish_ms = publish(n)
                    totals.clear()
                    if os.getenv('R2C_PLANS') and n >= plan_at:
                        totals['padded'] = 1
                    row = await invoke()
                    row['publish_ms'] = publish_ms
                    samples.append(row)
                    plays += n
                log('change-' + str(n), samples)
                totals.pop('padded', None)
                with w.engine.ledger.snapshot() as tx:
                    assert tx.execute("SELECT count(*) FROM practice_event WHERE kind='play'").fetchone()[0] == plays + padding
                    assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
                if os.getenv('R2C_PLANS') and n >= plan_at:
                    return
            for key, n in (('warm', 11), ('image', 5)):
                samples = []
                for _ in range(n):
                    totals.clear()
                    samples.append(await invoke(key == 'image'))
                log(key, samples)
            tracemalloc.start()
            try:
                await invoke()
                heap = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            with conn, conn.cursor() as cur:
                cur.execute('SELECT sum(octet_length(value)), count(*) FROM growth.makina_progress WHERE run_id=%s',
                            (run_id,))
                data, rows = cur.fetchone()
            print('R2C_BYTES', size, 'warm_peak', heap, 'derived', int(data), 'buckets', rows, 'leases', len(pool.open), flush=True)
        totals.clear()
        with meter(monkeypatch, totals):
            log('new_connections', [await invoke()])

    try:
        asyncio.run(run())
    finally:
        pool.close()
