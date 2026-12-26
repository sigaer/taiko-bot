"""Exercise real service authentication, grants and connection returns in the disposable upgrade lab.

DA2_PG_BIN=/path/to/pg16/bin python -IB tests/da2/r2c_pool.py
"""
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


async def benchmark():
    import r2c_upgrade_stage as stage
    pin = stage.verify_lab()
    stage.service(pin)
    from da2.ops import access, production
    from r2c_upgrade_journey import execute, resume, query, START, iso
    from taiko_bot.makina.presentation.image import available_font, render_text_image
    from taiko_bot.makina import service
    from taiko_bot.runtime.player.makina import _open_runtime
    from taiko_bot.runtime.request_timing import RequestTrace

    w, _ = resume(stage.WORK / "postgres", stage.WORK / "postgres.json", "candidate", "postgres")
    w.now = START + 1500
    font = available_font('/no-assets')
    seq = 0
    meter = Counter()
    statements = Counter()
    connect = stage.psycopg2.connect

    class Counted(stage.extensions.cursor):
        def execute(self, sql, *args, **kwargs):
            before = perf_counter()
            result = super().execute(sql, *args, **kwargs)
            elapsed = (perf_counter() - before) * 1000
            meter['sql'] += 1
            meter['sql_ms'] += elapsed
            if isinstance(sql, str):
                role = sql.startswith('SET LOCAL ROLE ')
                grant = 'SET TRANSACTION ISOLATION LEVEL' in sql
                if role or grant:
                    meter['activation_ms'] += elapsed
                if grant:
                    meter['grant_commands'] += 1
                    if role:
                        meter['batched_grants'] += 1
            statements[' '.join(str(sql).split())[:90]] += 1
            if sql == 'DISCARD ALL':
                meter['returned'] += 1
            return result

    def counted_connect(*args, **kwargs):
        before = perf_counter()
        result = connect(*args, cursor_factory=Counted, **kwargs)
        meter['opens'] += 1
        meter['login_ms'] += (perf_counter() - before) * 1000
        return result

    entry = SimpleNamespace(create_provider=lambda: w.fx.provider)

    async def visit(image=False, *, open_rules=False):
        nonlocal seq
        seq += 1
        replies = []

        async def deliver(reply, verify):
            if image:
                data = await asyncio.to_thread(render_text_image, reply, font)
                assert data.getbuffer().nbytes > 10000
            verify()
            replies.append(reply)

        trace = RequestTrace(platform='onebot_v11', profile='center')
        meter.clear()
        statements.clear()
        before = perf_counter()
        with trace.activate():
            reader, engine = (None, None) if open_rules else (w.fx.reader, w.engine)
            await service.handle_text(w.fx.actor, "makina", reader, engine, None, send_rendered=deliver,
                                      open_runtime=(lambda: _open_runtime(entry)) if open_rules else None,
                                      clock=lambda: w.now, request_key=f"pool/{seq}", conversation="synthetic")
        meter['ms'] = (perf_counter() - before) * 1000
        assert len(replies) == 1 and replies[0].card and meter['returned'] > 0
        meter.update(trace.counts)
        for span in trace.spans:
            meter[span['name']] += span['duration_ms']
        return meter.copy()

    def emit(kind, samples):
        result = {k: round(median(s[k] for s in samples), 2) for k in sorted(set().union(*samples))}
        result['p95'] = round(sorted(s['ms'] for s in samples)[-1], 2)  # nearest rank, n <= 19
        print("R2C_POOL", size, idle, kind, len(samples), json.dumps(result), flush=True)

    for size in (50, 380, 1500):
        signatures = set()
        pattern = None
        w.now += 300
        # A bigger catalog is not a request to simulate hundreds of fresh
        # plays. These rows predate adoption and use their original clocks.
        w.rows.extend(dict(w.rows[0], song_no=i, update_datetime=iso(START-7200))
                      for i in range(len(w.rows)+1, size+1))
        w.publish(w.now - 10)
        before = query(w, 'SELECT COUNT(*) FROM practice_event')
        execute(w, "settle")  # consume the new Publication before timing connection pools
        assert query(w, 'SELECT COUNT(*) FROM practice_event') == before
        for idle in (1, 3, 4):
            if production._pool:
                production._pool.pool.closeall()
                production._pool = None

            with patch.object(stage.psycopg2, 'connect', counted_connect):
                pool = production.pool(retain=idle).pool
                assert (pool.minconn, pool.maxconn) == (idle, access.BUDGET["bot"][0])
                emit("first", [await visit()])
                # The first two confirmed deliveries can each consume an
                # unseen event. Retain these measurements separately.
                emit("next", [await visit()])
                for name, image, n in (("warm", False, 11), ("image", True, 5)):
                    samples = []
                    for _ in range(n):
                        samples.append(await visit(image))
                        if pattern is None:
                            pattern = statements.copy()
                        assert pattern == statements, (statements-pattern, pattern-statements)
                    emit(name, samples)
                    signatures.update((s['grant_verifications'], s['returned'], s['sql']) for s in samples)
                    assert all(s['grant_verifications'] >= 7 and s['grant_commands'] == s['batched_grants'] > 0
                               for s in samples)
                    if idle >= 3:
                        assert all(s['opens'] == 0 for s in samples)
                # Keep the original direct-service series intact. Include
                # the registered reader, policy and live PG rule lease too.
                if idle == 3:
                    env = dict(TAIKO_CENTER_ROOT=str(w.fx.root), TAIKO_USERDATA_DIR=str(w.fx.userdata),
                               TAIKO_R21_STATE=str(w.fx.batches), TAIKO_MAKINA_STATE=str(w.path.parent))
                    with patch.dict(os.environ, env):
                        for name, image, n in (("entry", False, 11), ("entry_image", True, 5)):
                            samples = [await visit(image, open_rules=True) for _ in range(n)]
                            assert all(s['makina.open_runtime'] > 0 and s['opens'] == 0
                                       and s['grant_verifications'] >= 7
                                       and s['grant_commands'] == s['batched_grants'] > 0 for s in samples)
                            emit(name, samples)
                assert query(w, 'SELECT COUNT(*) FROM practice_event') == before
                pool = production._pool.pool
                assert len(pool._pool) == idle and not pool._used
                assert all(c.get_transaction_status() == stage.extensions.TRANSACTION_STATUS_IDLE
                           for c in pool._pool)
        assert len(signatures) == 1, signatures
    production._pool.pool.closeall()
    with stage.admin() as db, db.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_stat_activity WHERE usename='taiko_bot'")
        assert cur.fetchone() == (0,)


def run():
    import r2c_upgrade as lab
    lab.isolate()
    sys.path.insert(0, str(lab.ROOT))
    from taiko_bot.makina.release_calendar import ANCHOR
    with lab.cluster() as (work, pg, tools):
        old = work / "main"
        lab.export_main(old, lab.MAIN)
        env = lab.environment(work, pg, tools, ANCHOR)
        lab.run(sys.executable, "-IB", lab.STAGE, "init", "1500", cwd=old, env=env)
        lab.run(sys.executable, "-IB", lab.STAGE, "journey", "baseline", "postgres", cwd=old, env=env)
        lab.run(sys.executable, "-IB", lab.STAGE, "upgrade", "candidate", cwd=lab.ROOT, env=env)
        lab.run(sys.executable, "-IB", Path(__file__).resolve(), "sample", cwd=lab.ROOT, env=env)
    print("PASS. Private cluster, exports, synthetic accounts and service credentials removed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["sample"]:
        asyncio.run(benchmark())
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit("No database options are accepted")
