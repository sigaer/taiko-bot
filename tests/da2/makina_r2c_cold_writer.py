"""Opt-in paired PG cold rebuild. Never commit a replay to the synthetic archive."""
from collections import Counter
from contextlib import contextmanager
import os
from time import perf_counter

import pytest
from makina_r2c_single import _seed, _Pool
from test_growth_postgres import db, execute, world  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')
TABLES = ('practice_sync_cursor', 'makina_progress', 'growth_memory', 'personal_memory', 'achievement_unlock',
          'inventory_entitlement', 'makina_review', 'reward', 'profile', 'makina_setting')


class Rewind(Exception):
    pass


def test_writer(db, world, monkeypatch):
    from taiko_bot.makina import progress_index, practice_revision, chapter_evidence
    from taiko_bot.runtime.request_timing import RequestTrace

    size = int(os.getenv('R2C_SINGLE', '30000'))
    w = world(self_selected=True)
    player, pool = w.fx.player, _Pool(monkeypatch)
    _seed(w, *db, size)
    transaction = w.engine.ledger.transaction
    states = []
    durations = []

    @contextmanager
    def measure(**options):
        with transaction(**options) as tx:
            start = perf_counter()
            yield tx
            durations.append(round((perf_counter() - start) * 1000, 1))
            # Exclude the audit and the rollback from the measured interval.
            states.append({name: Counter(tuple(r) for r in tx.execute(
                f'SELECT * FROM {name} WHERE player=?', (player,))) for name in TABLES})
            assert states[-1] == states[0]
            assert states[-1]['makina_review'] and states[-1]['personal_memory']
            if len(states) == 1:
                assert progress_index.audit(tx, player, w.engine.rules, deep=True)
            raise Rewind()

    monkeypatch.setattr(w.engine.ledger, 'transaction', measure)

    def original(alias='e'):
        # Consume the same non-null account argument, always make the
        # original per-event successor check, even on an uncorrected run.
        return f'(? IS NOT NULL AND ({practice_revision.current(alias)}))'

    def full_sort(n, items, *, key):
        return sorted(items, key=key)[:n]

    try:
        with pool.active():
            for mode in ('original', 'bounded', 'bounded', 'original'):
                trace = RequestTrace(platform='onebot_v11', profile='center')
                with monkeypatch.context() as hook, trace.activate(), pytest.raises(Rewind):
                    if mode == 'original':
                        hook.setattr(practice_revision, 'for_player', original)
                        hook.setattr(chapter_evidence, 'nsmallest', full_sort)
                    execute(w)
                times = {s['name']: round(s['duration_ms'], 1) for s in trace.spans if s['duration_ms'] > 100}
                print('R2C_WRITER', mode, size, durations[-1], times, flush=True)
            assert len(states) == 4
            print('R2C_PARITY', {t: sum(c.values()) for t, c in states[0].items()}, flush=True)
    finally:
        pool.close()
