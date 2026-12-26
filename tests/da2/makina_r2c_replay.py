"""Paired, opt-in PG probe of a first replay. Use R2C_SINGLE=30000 or 100000."""
from collections import Counter
import os
from time import perf_counter

import pytest
from makina_r2c_single import _seed, _Pool
from test_growth_postgres import db, world  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


def test_first_replay(db, world, monkeypatch):  # noqa: F811
    from taiko_bot.makina import achievements, progress_index as index, progress_buckets

    size = int(os.getenv('R2C_SINGLE', '30000'))
    w = world(self_selected=True)
    pool = _Pool(monkeypatch)
    _seed(w, *db, size)
    probe = index._prior_groups
    meter = Counter()

    def timed(conn, player, keys, through):
        if through is not None:
            meter['keys'] += len(keys)
            meter['queries'] += (len(keys) + 199) // 200
        start = perf_counter()
        result = probe(conn, player, keys, through)
        meter['probe_ms'] += (perf_counter() - start) * 1000
        return result

    monkeypatch.setattr(index, '_prior_groups', timed)
    player, rules = w.fx.player, w.engine.rules
    try:
        with pool.active(), w.engine.ledger.snapshot() as conn:
            mark = index._mark(conn, player)
            expected = None
            for use_prefix in (False, True, True, False):
                meter.clear()
                with monkeypatch.context() as hook:
                    if not use_prefix:
                        hook.setattr(progress_buckets, 'PlayPrefix', lambda: None)
                    start = perf_counter()
                    state, groups = index._advance(conn, player, rules, mark)
                    meter['total_ms'] = (perf_counter() - start) * 1000
                if expected is None:
                    expected = state, groups.known
                assert (state, groups.known) == expected
                assert state['counts']['practice'] == 19 * size // 20
                print('REPLAY', size, 'filtered' if use_prefix else 'all',
                      {key: round(value, 2) for key, value in meter.items()}, flush=True)
            assert index._result(state, rules) == achievements.progress(conn, player, rules)
    finally:
        pool.close()
