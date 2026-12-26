"""Opt-in component timing on a disposable PG run. All observations are synthetic.

Use the same file on the round-two export and the candidate. Spans include
their children. Tracing neither changes results nor logs application data.
"""
import asyncio
from collections import Counter
from functools import wraps
import json
import inspect
import os
from statistics import median
from time import perf_counter

import pytest

from makina_r2_benchmark import _Pool, _count_calls
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2_cost import _pad

pytestmark = pytest.mark.usefixtures("score_contracts")


def test_cost(world, db, monkeypatch):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import (achievements, chapters, continuous_settlement, correspondence, goal_rewards,
                                  goal_shortlist, keepsakes, memories, native, service, visits)
    from taiko_bot.makina.presentation.image import available_font, render_text_image
    from taiko_bot.makina.reward_weeks import WEEK, week_start
    from taiko_bot.runtime.request_timing import RequestTrace

    w = world()
    conn, run = db
    w.now = 1799114400  # 2027-01-05 Shanghai
    font = available_font('/unused')
    serial, pool, totals = 0, _Pool(monkeypatch), Counter()
    count = int(os.getenv('R2C_PAD', '30000'))
    loops = int(os.getenv('R2C_LOOPS', '5'))
    platform = dict(conversation='lab') if 'conversation' in inspect.signature(service.handle_text).parameters else {}

    def monitor(owner, attr):
        if not hasattr(owner, attr):
            return
        original = getattr(owner, attr)

        @wraps(original)
        def timed(*args, **kwargs):
            start = perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                key = owner.__name__.split('.')[-1] + '.' + attr
                totals[key] += (perf_counter() - start) * 1000

        monkeypatch.setattr(owner, attr, timed)

    for method in [(native.NativeGrant, '_verify'), (continuous_settlement, 'settle'),
                   (continuous_settlement, '_consume'), (continuous_settlement, 'award_weeks'),
                   (goal_rewards, 'award'), (goal_shortlist, 'refresh'), (achievements, 'reconcile'),
                   (memories, 'reconcile'), (keepsakes, 'settle'), (correspondence, 'settle'),
                   (chapters, 'settle'), (visits, 'acknowledge')]:
        monitor(*method)

    async def send(png=False):
        nonlocal serial
        serial += 1
        sent = []
        totals.clear()

        async def receive(reply, verify):
            if png:
                now = perf_counter()
                await asyncio.to_thread(render_text_image, reply, font)
                totals['image'] += 1000 * (perf_counter() - now)
            verify()
            sent.append(True)

        trace = RequestTrace(platform='onebot_v11', profile='center')
        start = perf_counter()
        with trace.activate():
            await service.handle_text(w.fx.actor, 'makina', w.fx.reader, w.engine, None,
                                      send_rendered=receive, clock=lambda: w.now, request_key=f'timing/{serial}', **platform)
        assert sent == [True]
        totals['overall'] = 1000 * (perf_counter() - start)
        for span in trace.spans:
            totals[span['name']] += span['duration_ms']
        return totals.copy()

    def play(song, delay=180):
        w.now += delay
        row = w.rows[song - 1]
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=row['high_score'] + 10, update_datetime=iso(w.now - 20))
        w.publish(w.now - 5)

    async def measure(name, n=1, *, png=False, song=None, delay=180):
        samples = []
        for _ in range(n):
            if song:
                play(song, delay)
            samples.append(await send(png))
        keys = sorted(set().union(*samples))
        print('R2C', name, n, json.dumps({k: round(median(s[k] for s in samples), 2) for k in keys}))

    async def exercise():
        with pool.active():
            await measure('first')
            await measure('new', loops, song=2)
            await measure('self', loops, song=3)
            await measure('warm', loops)
            await measure('png', 3, png=True)
            await measure('week', song=2, delay=WEEK)
            await measure('month', song=3, delay=4 * WEEK)
            await measure('year', song=2, delay=52 * WEEK)
            if count:
                _pad(conn, run, count, week_start(w.now) - 3 * WEEK)
                with conn, conn.cursor() as cur:
                    cur.execute("DELETE FROM growth.practice_observation WHERE run_id=%s AND chart LIKE 'old/%%'", (run,))
                await measure('warm-large', loops)
                await measure('rebuild-large', song=2)
                from taiko_bot.makina import progress_index
                with w.engine.ledger.snapshot() as tx:
                    assert progress_index.audit(tx, w.fx.player, w.engine.rules)
                await measure('new-large', loops, song=2)
                await measure('self-large', loops, song=3)
                with w.engine.ledger.snapshot() as tx:
                    assert progress_index.audit(tx, w.fx.player, w.engine.rules)
        calls = Counter()
        with _count_calls(monkeypatch, calls):
            await send()
        print('R2C calls', dict(calls))

    try:
        asyncio.run(exercise())
    finally:
        pool.close()
