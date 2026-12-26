"""Opt-in timing of the first mutation transaction, page reads and confirmed text reply.

Run on a fresh disposable DA2 database using the same fixture on both revisions.
The outer transaction time starts after acquiring the writer and includes commit
and returning the session. The page time is a subset of that on the new path.
"""
from collections import defaultdict
from contextlib import contextmanager
import gc
import json
import os
from statistics import median
from time import perf_counter

import pytest

from makina_r2_benchmark import _Pool
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2_cost import _pad
from test_makina_r2b_bond import opening
from test_makina_r2c_audit import begin

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


def test_actions(world, db, monkeypatch):
    from taiko_bot.makina import service
    from taiko_bot.makina.reward_weeks import WEEK, week_start
    from test_r2c_action_snapshot import prepare, submit

    pool = _Pool(monkeypatch)
    w = begin(world)
    count = int(os.environ.get('R2C_PAD', '30000'))
    loops = int(os.environ.get('R2C_LOOPS', '11'))
    opening(w, week_start(w.now) - 4 * WEEK, bond=8, sand=5000)
    ledger = w.engine.ledger
    transaction, page, render = ledger.transaction, w.engine._page, service.render
    active = False
    sample = {}
    collection = None

    def note_collection(phase, info):
        # Measure interpreter pauses without changing thresholds, forcing a
        # collection, or subtracting time from the user-visible measurements.
        nonlocal collection
        if phase == 'start':
            collection = perf_counter() if active else None
        elif collection is not None and active:
            sample['gc'] += perf_counter() - collection
            sample['generation'] = max(sample['generation'], info['generation'])
            collection = None

    @contextmanager
    def writer(**options):
        nonlocal active
        with transaction(**options) as tx:
            if options.get('receipt') or 'writer' in sample:
                yield tx
                return
            sample['gc'], sample['generation'] = 0., -1
            start = perf_counter()
            active = True
            yield tx
        active = False
        sample['writer'] = perf_counter() - start

    def assemble(*args, **kwargs):
        start = perf_counter()
        sample['inside'] = active
        model = page(*args, **kwargs)
        sample['page'] = perf_counter() - start
        return model

    def outside(*args, **kwargs):
        assert not active and 'writer' in sample
        return render(*args, **kwargs)

    def measure(rows, actions):
        times = defaultdict(list)
        for i in range(loops + 2):
            for name, choices in actions.items():
                sample.clear()
                command, expected = choices[i % 2]
                start = perf_counter()
                reply = submit(w, command, f'bench-{rows}-{name}-{i}')
                sample['total'] = perf_counter() - start
                assert expected in reply.text, reply.text[:140]
                assert 'inside' in sample
                if i >= 2:
                    times[name].append(sample.copy())
        for name, samples in times.items():
            inside = {s['inside'] for s in samples}
            assert len(inside) == 1
            summary = {k: round(median(s[k] for s in samples) * 1000, 2) for k in ('writer', 'page', 'total')}
            ordered = sorted(samples, key=lambda s: s['writer'])
            peak = ordered[-1]
            p95 = ordered[(95 * len(samples) + 99) // 100 - 1]
            summary.update(max_writer=round(peak['writer'] * 1000, 2),
                           writer_p95=round(p95['writer'] * 1000, 2),
                           peak_writer_gc=round(peak['gc'] * 1000, 2),
                           peak_writer_generation=peak['generation'],
                           max_total=round(max(s['total'] for s in samples) * 1000, 2))
            print('R2C_ACTION', rows, name, loops, int(inside.pop()), json.dumps(summary), flush=True)

    gc.callbacks.append(note_collection)
    try:
        with pool.active():
            number, _, plays = prepare(w)
            submit(w, '商品 221', 'setup-price')
            assert '兑换成功' in submit(w, '兑换 221', 'setup-buy').text
            actions = {
                'nickname': (('称呼 小夏', '现在叫你「小夏」'), ('称呼 默认', '恢复成默认')),
                'wishlist': (('收藏目标 222', '葡萄鼓面'), ('收藏目标 223', '焙茶午后')),
                'favorite': (('收藏回忆 ' + number, '已收藏'), ('取消收藏 ' + number, '已移出收藏')),
                'list': ((plays[0], '自选 · 编号 1'), ('移出清单 1', '移出来了')),
                'wear': (('装备 221', '使用中'), ('卸下 配色', '配色\n原来的样子')),
                'direction': (('方向 探索', '练习方向 · 探索'), ('方向 皇冠', '练习方向 · 皇冠')),
                'quote': (('商品 300', '可兑换'), ('商品 301', '可兑换')),
                'hints': (('习惯提示 关', '习惯提示已关闭'), ('习惯提示 开', '习惯提示已打开')),
            }
            for rows in ((0, count) if count else (0,)):
                if rows:
                    _pad(*db, count, week_start(w.now) - 3 * WEEK)
                with monkeypatch.context() as hooks:
                    hooks.setattr(ledger, 'transaction', writer)
                    hooks.setattr(w.engine, '_page', assemble)
                    hooks.setattr(service, 'render', outside)
                    measure(rows, actions)
                if loops % 2:
                    assert '移出来了' in submit(w, '移出清单 1', 'reset-' + str(rows)).text
                    assert '已移出收藏' in submit(w, '取消收藏 ' + number, 'reset-card-' + str(rows)).text
    finally:
        gc.callbacks.remove(note_collection)
        pool.close()
