"""The same synthetic request sequence against a committed version or this checkout. One command per version:

    r2_performance.py --version original        (then round1, then current)

Only one version may run at a time. Nothing here may need a feature that the older trees lack.
"""
import argparse
import asyncio
from collections import Counter
from contextlib import contextmanager
import functools
import gc
import inspect
import json
from math import ceil
import os
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

VERSIONS = dict(original='c4644b20632174e7443f2a5b28e2b664063a9aac',
                round1='a45b74c1f4ebf4a3879697ee1aec7d39438849f4')
PEERS = 4


def forget():
    """What a restarted process has not loaded yet: every memo of the application itself."""
    for item in gc.get_objects():
        if isinstance(item, functools._lru_cache_wrapper) and (getattr(item, '__module__', '') or '').startswith(
                ('taiko_bot', 'taiko_store', 'sakura_taiko_core')):
            item.cache_clear()


def fill_history(path, old_week, n):
    """Non-economic padding in older indexed ranges only. Do not run sync after padding."""
    if not Path(path).resolve().is_relative_to(Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)):
        raise ValueError('isolated scale fixture required')
    if n <= 0:
        return
    with sqlite3.connect(path) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('INSERT INTO cycle SELECT player,?,?,?,frozen_publication,rules,starting_crowns,'
                     'original_cap,? FROM cycle ORDER BY week DESC LIMIT 1',
                     (old_week, old_week+604800, old_week+604800, old_week+604800))
        conn.execute('CREATE TEMP TABLE numbers(n INTEGER PRIMARY KEY)')
        conn.executemany('INSERT INTO numbers VALUES(?)', ((i,) for i in range(1, n+1)))
        conn.execute("""INSERT INTO reward(id,player,week,kind,entitlement,at,reason,reference,rule_version,normalization_version)
                        SELECT -n,player,?,'Padding','old/'||n,?,'padding','{}','qa','qa'
                        FROM player,numbers""", (old_week, old_week))
        conn.execute("""INSERT INTO practice_event(id,player,chart,kind,event_key,publication,grade,
                         occurred_at,reward_week,spec,detail,observed_at)
                        SELECT -n,player,'song:2:course:4','play','qa/'||n,'old/'||n,'A',?,?,'{}','{}',?
                        FROM player,numbers""", (old_week, old_week, old_week))
        conn.execute("""INSERT INTO practice_target(id,player,goal_key,spec,status,created_at)
                        SELECT -n,player,'qa/'||n,'{}','invalid',? FROM player,numbers""", (old_week,))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='makina_visit'").fetchone():
            conn.execute("""INSERT INTO makina_visit(id,player,request_key,delivered_at,page,copy_id)
                            SELECT -n,player,'old/'||n,?,'主页','archive' FROM player,numbers""", (old_week,))


@contextmanager
def cost():
    # SQL text, bindings, player identifiers and paths never leave the process.
    totals = Counter()
    original = sqlite3.connect
    def traced(*args, **kwargs):
        conn = original(*args, **kwargs)
        totals['connections'] += 1
        def trace(sql):
            totals['sql'] += 1
            totals[sql.strip().split()[0].lower()] += 1
        def progress():
            totals['steps'] += 100
            return 0
        conn.set_trace_callback(trace)
        conn.set_progress_handler(progress, 100)
        return conn
    with patch.object(sqlite3, 'connect', traced):
        yield totals


def summary(values):
    values = sorted(values)
    return dict(n=len(values), median=round(statistics.median(values), 2),
                p95=round(values[ceil(.95*len(values))-1], 2))


async def bench(options):
    import experience
    from experience import NativeFixture, World, iso
    from taiko_bot.makina.goal_rewards import TABLES
    from taiko_bot.makina.service import handle_text
    from taiko_bot.makina.presentation.image import available_font, render_text_image

    clock = TABLES[0][0] + 34 * 3600
    font = available_font('/unused')
    key = 'request_key' in inspect.signature(handle_text).parameters
    serial = 0

    async def measure(w, *, image=False, command='makina'):
        nonlocal serial
        serial += 1
        kwargs = dict(request_key=f'synthetic-{serial}') if key else {}
        async def send(reply, verify):
            if image:
                await asyncio.to_thread(render_text_image, reply, font)
            verify()
        start = perf_counter()
        await handle_text(w.fx.actor, command, w.fx.reader, w.engine, None,
                          clock=lambda: w.now, send_rendered=send, **kwargs)
        return 1000*(perf_counter()-start)

    def room(root, *, book=0):
        w = World(root, delivered=False)
        w.now = clock
        if book:
            # A long score book, all of it on the released shelf, but no additional recommendation.
            songs = range(31, 31 + book)
            for name in ('song_data.json', 'song_data_raw.json'):
                path = w.fx.songs / name
                rows = json.loads(path.read_text())
                rows += [dict(rows[0], id=n, song_name=f'合成曲 {n}') for n in songs]
                path.write_text(json.dumps(rows, ensure_ascii=False))
            w.rows += [dict(w.rows[0], song_no=n) for n in songs]
        w.publish(clock-60)
        w.fx.offer(w.pool())
        w.deliver()
        return w

    def practice(w, songs, score):
        w.now += 120
        for song in songs:
            row = w.rows[song-1]
            row.update(stage_cnt=row['stage_cnt']+1, clear_cnt=row['clear_cnt']+1, high_score=score,
                       update_datetime=iso(w.now-20))
        w.publish(w.now-5)

    async def ready(root, **options):
        w = room(root, **options)
        await measure(w)
        practice(w, (2, 16), 945000)
        await measure(w, command='makina 结算')
        for _ in range(3):
            await measure(w)
        return w

    result = {}
    scratch = os.environ['QA_RUN_TMPDIR']
    cold, change, again, restart = [], [], [], []
    for _ in range(options.cold):
        with tempfile.TemporaryDirectory(dir=scratch) as root:
            w = room(root)
            cold.append(await measure(w))
            practice(w, (2,16), 945000)
            change.append(await measure(w))
            again.append(await measure(w))
            forget()
            restart.append(await measure(w))
    result['first'] = summary(cold)
    result['new_scores'] = summary(change)
    result['repeat_after_scores'] = summary(again)
    result['restart'] = summary(restart)
    with tempfile.TemporaryDirectory(dir=scratch) as root:
        w = await ready(root, book=options.book)
        result['long_book'] = dict(text=summary([await measure(w) for _ in range(options.loops)]))
    with tempfile.TemporaryDirectory(dir=scratch) as root:
        rooms = []
        for n in range(PEERS):
            folder = Path(root) / str(n)
            folder.mkdir()
            # Another player and platform account each, so that the requests do not wait for one another.
            def fixture(path, source, number=n):
                fx = NativeFixture(path, str(20000 + number), source)
                fx.actor = f'onebot_v11:{200000 + number}'
                fx.state.records = [(1, fx.actor, fx.player, 1, 1, source, 0)]
                return fx
            with patch.object(experience, 'NativeFixture', fixture):
                rooms.append(await ready(folder))
        values = []
        for _ in range(max(1, options.loops // 4)):
            values += await asyncio.gather(*(measure(w) for w in rooms))
        burst = []
        for _ in range(max(1, options.loops // 8)):
            burst += await asyncio.gather(*(measure(rooms[0]) for _ in range(PEERS)))
        result['concurrent'] = dict(players=summary(values), one_player=summary(burst))
    with tempfile.TemporaryDirectory(dir=scratch) as root:
        w = room(root)
        await measure(w)
        # Keep eight verified source anchors at the front in both measurements.
        for score in range(820100, 820800, 100):
            practice(w, (2,), score)
            await measure(w, command='makina 结算')
        practice(w, (2, 16), 945000)
        await measure(w, command='makina 结算')
        practice(w, (10,), 900000)
        await measure(w, command='makina 结算')
        for n in (0, options.rows):
            fill_history(w.path, TABLES[0][0]-4*604800, n)
            for _ in range(3):
                await measure(w)
            await measure(w, image=True)
            # Latency is collected with instrumentation off. Cost is a separate pass.
            plain = [await measure(w) for _ in range(options.loops)]
            images = [await measure(w, image=True) for _ in range(options.images)]
            aggregate = Counter()
            for _ in range(5):
                with cost() as counts:
                    await measure(w)
                aggregate.update(counts)
            result[f'old_{n}'] = dict(text=summary(plain), png=summary(images),
                                      cost={k: v/5 for k, v in sorted(aggregate.items())})
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--version', choices=(*VERSIONS, 'current'), default='current')
    parser.add_argument('--book', type=int, default=1200)
    parser.add_argument('--loops', type=int, default=31)
    parser.add_argument('--cold', type=int, default=9)
    parser.add_argument('--images', type=int, default=11)
    parser.add_argument('--rows', type=int, default=30_000)
    opts = parser.parse_args()
    if (os.getenv('TAIKO_DA2_RUN_ID') or not os.environ.get('QA_RUN_TMPDIR')
            or not os.environ.get('QA_EVIDENCE_DIR') or min(opts.cold, opts.loops, opts.rows, opts.images) < 1):
        parser.error('run only in a disposable QA vault with positive sizes')
    root = opts.source.resolve(strict=True)
    if opts.version in VERSIONS:
        archive = subprocess.run(['git', '-C', str(root), 'archive', VERSIONS[opts.version]], check=True, capture_output=True)
        root = Path(tempfile.mkdtemp(dir=os.environ['QA_RUN_TMPDIR'])).resolve()
        subprocess.run(['tar', '-x', '-C', str(root)], input=archive.stdout, check=True)
    sys.path[:0] = [str(root), str(root / 'packages/taiko-application/src'), str(root / 'tests/makina')]
    result = dict(asyncio.run(bench(opts)), version=opts.version)
    report = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2)
    (Path(os.environ['QA_EVIDENCE_DIR']) / 'performance.txt').write_text(report, encoding='utf8')
    print(report)


if __name__ == '__main__':
    main()
