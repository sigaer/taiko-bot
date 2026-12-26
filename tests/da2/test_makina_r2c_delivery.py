"""Real OS workers, independent PostgreSQL sessions and a synthetic acknowledgement boundary."""
import asyncio
from multiprocessing import get_context
import os
from time import perf_counter

import pytest
from test_growth_postgres import db, world  # noqa: F401

pytestmark = [pytest.mark.usefixtures("score_contracts"), pytest.mark.skipif(
    not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]


def _ask(w, command, key, send):
    from taiko_bot.makina import service
    return asyncio.run(service.handle_text(w.fx.actor, command, w.fx.reader, w.engine, None, send_rendered=send,
                                          request_key=key, conversation='synthetic-group', clock=lambda: w.now))


def _worker(w, command, key, started, release, outcomes, *, fail=False):
    from psycopg2 import OperationalError
    from taiko_bot.makina import service, visits
    replies = []
    if fail:
        write = visits.write

        def interrupt(*args, **kwargs):
            write(*args, **kwargs)
            raise OperationalError('synthetic loss before confirmation commit')

        visits.write = interrupt

    async def receive(reply, verify):
        verify()
        replies.append(True)
        started.set()
        assert release.wait(30)

    begin = perf_counter()
    assert _ask(w, command, key, receive)
    assert not service._UNSAVED
    outcomes.put((os.getpid(), len(replies), round((perf_counter() - begin) * 1000, 2)))


def test_multi_process_delivery_and_restart(world, db):  # noqa: F811
    from experience import iso
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.makina import progress_index
    ctx = get_context('fork')
    w = world()
    conn, run = db

    def rows(statement):
        with w.engine.ledger.snapshot() as tx:
            return tx.execute(statement).fetchall()

    async def ack(reply, verify):
        verify()

    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    assert _ask(w, 'makina', 'first', ack)
    w.now += 1200
    w.rows[2].update(stage_cnt=9, high_score=868500, update_datetime=iso(w.now - 20))
    w.publish(w.now - 5)

    def race(command, key, n=3, *, fail=False):
        # Each child opens its own lab sessions. Only the parent uses the
        # admin fixture connection, including the in-flight writer probe.
        start, release, outcomes = ctx.Event(), ctx.Event(), ctx.Queue()
        children = [ctx.Process(target=_worker, args=(w, command, key, start, release, outcomes),
                                kwargs=dict(fail=fail)) for _ in range(n)]
        try:
            for child in children:
                child.start()
            assert start.wait(25)
            # All but the transport owner finish while its send is blocked.
            done = [outcomes.get(timeout=25) for _ in range(n-1)]
            assert all(count == 0 for _, count, _ in done)
            with conn, conn.cursor() as cur:
                cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))', (f'{run}/growth-ledger/',))
                assert cur.fetchone() == (True,)
            release.set()
            done.append(outcomes.get(timeout=25))
            assert len({pid for pid, _, _ in done}) == n
            assert [count for _, count, _ in done][-1] == 1
            print(key, 'worker ms, owner last', [elapsed for _, _, elapsed in done])
        finally:
            release.set()
            for child in children:
                child.join(10)
                if child.is_alive():
                    child.kill()
                    child.join()
            outcomes.close()
            outcomes.join_thread()
        assert all(child.exitcode == 0 for child in children)

    race('makina', 'practice')
    assert rows("SELECT count(*) FROM practice_event WHERE kind='play'") == [(1,)]
    assert rows('SELECT count(slot) FROM weekly_reward_opportunity') == [(1,)]
    race('makina 商店', 'ordinary')
    race('makina 收藏回忆 1', 'favorite')
    assert rows('SELECT count(favorite_at) FROM personal_memory') == [(1,)]
    earnings = rows('SELECT * FROM reward ORDER BY id')
    race('makina 分享 回忆 1', 'preview', 1, fail=True)
    assert not rows("SELECT 1 FROM makina_visit WHERE request_key='preview'")
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT 1 FROM makina_setting WHERE name LIKE ?', ('visit.retry.%',)).fetchall() == [(1,)]
    sent = []

    async def confirm(reply, verify):
        verify()
        sent.append(reply)

    assert _ask(w, 'makina 确认分享', 'confirmed', confirm)
    assert len(sent) == 1 and sent[0].card and sent[0].player == ''
    assert rows("SELECT count(*) FROM makina_visit WHERE request_key='preview'") == [(1,)]
    assert rows('SELECT count(*) FROM makina_visit') == [(6,)]
    assert not rows('SELECT 1 FROM makina_send_intent')
    assert rows('SELECT * FROM reward ORDER BY id') == earnings
    with w.engine.ledger.snapshot() as tx:
        assert not tx.execute('SELECT 1 FROM makina_setting WHERE name LIKE ?', ('visit.retry.%',)).fetchone()
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
    assert not w.path.exists()
