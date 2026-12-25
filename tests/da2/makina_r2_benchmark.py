"""Opt-in comparison on separate disposable databases. Run this file explicitly with pytest -s."""
import asyncio
from collections import Counter
import inspect
import json
import os
from time import perf_counter

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2_cost import _analyze, _pad, _read_cost, _touched

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def _count_calls(hook, counts):
    """Count application cursor calls, including lab connection checks, without retaining any SQL."""
    import psycopg2
    from psycopg2.extensions import cursor

    class Meter(cursor):
        def execute(self, query, *args, **kwargs):
            counts['execute'] += 1
            return super().execute(query, *args, **kwargs)

        def executemany(self, query, *args, **kwargs):
            counts['executemany'] += 1
            return super().executemany(query, *args, **kwargs)

    connect = psycopg2.connect

    def open_metered(*args, **kwargs):
        counts['connections'] += 1
        return connect(*args, cursor_factory=Meter, **kwargs)

    hook.setattr(psycopg2, 'connect', open_metered)


def test_compare_home(db, world, monkeypatch):  # noqa: F811
    from experience import iso
    from r2_performance import summary
    from taiko_bot.makina import goal_rewards
    from taiko_bot.makina.presentation.image import available_font, render_text_image
    from taiko_bot.makina.reward_weeks import WEEK, week_start
    from taiko_bot.makina.service import handle_text

    w = world()
    conn, run = db
    week = week_start(w.now)
    monkeypatch.setattr(goal_rewards, 'TABLES', ((week, goal_rewards.TABLES[0][1]),))
    font = available_font('/unused')
    visits = 'request_key' in inspect.signature(handle_text).parameters
    counter = 0

    async def send(command='makina', *, png=False):
        nonlocal counter
        counter += 1
        keys = dict(request_key=f'bench/{counter}') if visits else {}
        delivered = 0

        async def receive(reply, verify):
            nonlocal delivered
            if png:
                await asyncio.to_thread(render_text_image, reply, font)
            verify()
            delivered += 1

        start = perf_counter()
        await handle_text(w.fx.actor, command, w.fx.reader, w.engine, None,
                          send_rendered=receive, clock=lambda: w.now, **keys)
        elapsed = 1000 * (perf_counter() - start)
        assert delivered == 1
        return elapsed

    async def measure():
        for _ in range(4):
            await send()
        await send(png=True)
        plain = [await send() for _ in range(31)]
        pictures = [await send(png=True) for _ in range(15)]
        counts = Counter()
        with monkeypatch.context() as hook:
            _count_calls(hook, counts)
            for _ in range(5):
                await send()
        with _read_cost(monkeypatch) as plans:
            await send()
        assert counts['connections'] and counts['execute'] and plans
        return dict(text=summary(plain), png=summary(pictures),
                    calls={k: n / 5 for k, n in counts.items()}, growth_reads=len(plans),
                    blocks=sum(p['Plan']['Shared Hit Blocks'] + p['Plan']['Shared Read Blocks'] for p in plans),
                    max_rows=max(s[0] for p in plans for s in _touched(p['Plan'])))

    async def exercise():
        await send()
        for songs, score in [({2}, s) for s in range(820100, 820800, 100)] + [({2, 16}, 945000), ({10}, 900000)]:
            w.now += 120
            for row in w.rows:
                if row['song_no'] in songs:
                    row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                               high_score=score, update_datetime=iso(w.now - 20))
            w.publish(w.now - 5)
            await send('makina 结算')
        for _ in range(8):
            await send()
        _analyze(conn, visits=visits)
        small = await measure()
        _pad(conn, run, 30_000, week - 4 * WEEK, visits=visits)
        return dict(visits=visits, small=small, large=await measure())

    print(json.dumps(asyncio.run(exercise()), sort_keys=True))
    assert not w.path.exists()
