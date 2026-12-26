"""Opt-in lab probe for overlapping seasons and anniversary periods."""
from collections import Counter
import json
import os
from time import perf_counter

import pytest
from makina_r2c_single import _seed, _Pool
from test_growth_postgres import db, world  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


def test_closed_windows(db, world, monkeypatch):  # noqa: F811
    from taiko_bot.makina import chapters, chapter_evidence, chapter_windows
    from taiko_bot.portfolio.acceptance import digest

    size = int(os.getenv('R2C_WINDOWS', 30000))
    w = world(self_selected=True)
    pool = _Pool(monkeypatch)
    _seed(w, *db, size)
    window, moments = chapter_windows.read, chapter_evidence.period_experiences
    meter = Counter()

    def timed_window(*args):
        now = perf_counter()
        rows = window(*args)
        meter['read_rows'] += len(rows)
        meter['queries'] += 1
        meter['sql_ms'] += (perf_counter() - now) * 1000
        return rows

    def timed_moments(*args):
        now = perf_counter()
        result = moments(*args)
        meter['moments_ms'] += (perf_counter() - now) * 1000
        return result

    monkeypatch.setattr(chapter_windows, 'read', timed_window)
    monkeypatch.setattr(chapter_evidence, 'period_experiences', timed_moments)

    def sample(conn, grant, combined):
        start = chapters.origin(conn, w.fx.player, w.now)
        windows = list(chapters._ended(start, w.now))
        assert len(windows) > 20
        out = {}
        source = (chapter_windows.together(conn, grant.player_id, windows) if combined
                  else ((period, None) for period in windows))
        for (kind, number, first, end), rows in source:
            out[kind, first] = (chapters._season(conn, grant, number, w.now, rows=rows) if kind == 'season'
                                else chapters._year(conn, grant, start, number, w.now, rows=rows))
        return out

    try:
        with pool.active(), w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            seen = None
            for mode in ('separate', 'combined', 'combined', 'separate'):
                meter.clear()
                now = perf_counter()
                summary = sample(conn, grant, mode == 'combined')
                meter['total_ms'] = (perf_counter() - now) * 1000
                if seen is not None:
                    assert seen == summary
                if mode == 'separate':
                    full = meter.copy()
                else:
                    assert meter['queries'] < full['queries'] and meter['read_rows'] < .80 * full['read_rows']
                seen = summary
                print('WINDOW', size, mode, len(summary), digest([summary[key] for key in sorted(summary)])[:10],
                      json.dumps({k: round(v, 2) for k, v in meter.items()}), flush=True)
    finally:
        pool.close()
