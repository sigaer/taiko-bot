"""Opt-in calendar replay using real PG score publications and an isolated synthetic actor."""
import asyncio
from collections import Counter
from datetime import datetime, timedelta
import json
import os
from statistics import median
from time import perf_counter

import pytest
from makina_r2_benchmark import _Pool
from test_growth_postgres import db, world  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts')


@pytest.fixture(scope='module')
def stale_statistics(_score_template):
    """Freeze only a disposable database, shared by the two synthetic profiles."""
    if not os.getenv('R2C_STALE_YEARS'):
        yield None
        return
    from private_runtime import scratch_database

    with scratch_database(template=_score_template) as name, pytest.MonkeyPatch.context() as patch:
        patch.setenv('DA2_TEST_DB', name)
        yield name


def _statistics(db, database, *, freeze=False):
    from psycopg2 import sql

    conn, _ = db
    if not database or conn.get_dsn_parameters()['dbname'] != database:
        raise RuntimeError('only the dedicated calendar fixture may change planner statistics')
    with conn, conn.cursor() as cur:
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='growth'")
        for table, in cur.fetchall():
            command = 'ALTER TABLE {} SET (autovacuum_enabled=false)' if freeze else 'ANALYZE {}'
            cur.execute(sql.SQL(command).format(sql.Identifier('growth', table)))


@pytest.mark.parametrize('profile', ['occasional', 'frequent'])
def test_years(world, db, monkeypatch, profile, stale_statistics):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import progress_index, service
    from taiko_bot.makina.shared_experience_query import _FACTS
    from taiko_bot.makina.shared_experience_evidence import verify as check
    from taiko_bot.makina.release_calendar import ANCHOR, anniversary
    from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK
    from taiko_bot.runtime.request_timing import RequestTrace

    low = profile == 'occasional'
    if stale_statistics:
        _statistics(db, stale_statistics, freeze=True)
    w = world(catalog_size=50, self_selected=True)
    w.now = ANCHOR + 3600
    for song in range(len(w.rows) + 1, 51):
        w.rows.append(dict(song_no=song, level=4, high_score=820000, stage_cnt=8,
                           clear_cnt=1, best_score_rank=4, full_combo_cnt=0, dondaful_combo_cnt=0,
                           crown='silver', update_datetime=iso(w.now - 600)))
    w.publish(w.now - 20)
    if not low:
        w.fx.offer(w.pool())
        w.deliver()
    pool = _Pool(monkeypatch)
    request = 0
    checks = [1] if os.getenv('R2C_FIRST_YEAR') and not (low and stale_statistics) else [1, 3, 5]

    async def send(text='makina'):
        nonlocal request
        request += 1
        output = []

        async def receive(reply, verify):
            verify()
            output.append(reply)

        trace = RequestTrace(platform='onebot_v11', profile='center')
        before = perf_counter()
        with trace.activate():
            await service.handle_text(w.fx.actor, text, w.fx.reader, w.engine, None, send_rendered=receive,
                                      request_key=f'years/{request}', conversation='lab', clock=lambda: w.now)
        ms = Counter(total=(perf_counter() - before) * 1000)
        for span in trace.spans:
            ms[span['name']] += span['duration_ms']
        assert len(output) == 1 and output[0].card
        return ms, output[0].text

    def play(week):
        w.now = ANCHOR + week * WEEK + 86400 * 5 + 36000
        selected = (3,) if low else range(1, 15)
        for song in selected:
            row = w.rows[song - 1]
            changes = dict(stage_cnt=row['stage_cnt'] + 1, update_datetime=iso(w.now - 20))
            if not low:
                changes.update(high_score=min(999999, 899600 + 500 * week + song))
                if week in (9, 10):
                    changes.update(full_combo_cnt=row['full_combo_cnt'] + 1, crown='gold')
            row.update(changes)
        w.publish(w.now - 5)
        return len(selected)

    def inspect(years, total):
        start = perf_counter()
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
            assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
            player = w.fx.player
            kinds = Counter()
            for record in tx.execute(_FACTS + "e.kind IN ('play','growth-pb','growth-flag','growth-crown')", (player,)):
                assert check(record, grant=grant, now=w.now, conn=tx)
                kinds[record['kind']] += 1
            assert kinds['play'] == total
            # Each of the 14 songs improves until it reaches 999,999 at week 201.
            assert kinds['growth-pb'] == (0 if low else min(202, total // 14) * 14)
            weeks = tx.execute("""SELECT week,count(slot),sum(growth) FROM weekly_reward_opportunity
                                  WHERE player=? GROUP BY week""", (player,)).fetchall()
            assert len(weeks) == total // (1 if low else 14)
            assert all((slots, growth) == ((1, 8) if low else (12, 100)) for _, slots, growth in weeks)
            cap = tx.execute("""SELECT week,sum(bond) FROM reward WHERE player=?
                                GROUP BY week HAVING sum(bond)>4""", (player,)).fetchall()
            assert not cap
            if low:
                assert not tx.execute('SELECT 1 FROM practice_target WHERE player=?', (player,)).fetchone()
                assert not tx.execute("SELECT 1 FROM reward WHERE player=? AND kind='GoalReward'", (player,)).fetchone()
            else:
                assert tx.execute("SELECT 1 FROM reward WHERE player=? AND kind='GoalReward'", (player,)).fetchone()
            letters = [json.loads(raw) for raw, in tx.execute(
                "SELECT payload FROM makina_review WHERE player=? AND kind='year'", (player,))]
            assert len(letters) == years and sum(v['records'] for v in letters) == total
            if low:
                assert not any(v['goals'] or v['golds'] for v in letters)
            sizes = {table: tx.execute('SELECT count(*) FROM ' + table + ' WHERE player=?', (player,)).fetchone()[0]
                     for table in ('practice_event', 'makina_progress', 'reward', 'makina_review', 'makina_visit')}
        return dict(kinds=kinds, sizes=sizes, audit_ms=round((perf_counter()-start) * 1000, 2))

    def stats(samples):
        return {k: round(median(s[k] for s in samples), 2) for k in sorted(set().union(*samples))}

    async def exercise():
        total = 0
        times = []
        with pool.active():
            await send()
            day = datetime.fromtimestamp(ANCHOR, SHANGHAI).date()
            start = 0
            for years in checks:
                date = anniversary(day, years)
                # A Saturday routine, stopping before the exact anniversary.
                while day + timedelta(weeks=start, days=5) < date:
                    if not low or start % 4 == 0:
                        total += play(start)
                        sample, _ = await send()
                        times.append(sample)
                    start += 1
                w.now = int(datetime.combine(date, datetime.min.time(), SHANGHAI).timestamp()) + 7200
                if low and stale_statistics:
                    _statistics(db, stale_statistics)
                annual, text = await send('makina 周年')
                assert f'{years} 周年' in text
                reports = {}
                for page in ('回信', '月报', '季度', '成长对照', '习惯提示', '个人回忆', '共同经历'):
                    elapsed, _ = await send('makina ' + page)
                    reports[page] = round(elapsed['total'], 2)
                repeated = [(await send())[0] for _ in range(7)]
                result = inspect(years, total)
                result.update(years=years, profile=profile, visits=request, annual=stats([annual]), pages=reports,
                              recent=stats(times[-12:]), warm=stats(repeated), leases=len(pool.open))
                print('R2C_YEARS', json.dumps(result, ensure_ascii=False), flush=True)

    try:
        asyncio.run(exercise())
    finally:
        pool.close()
