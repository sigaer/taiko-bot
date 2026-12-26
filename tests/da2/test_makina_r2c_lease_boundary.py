"""Replay the last check after a slow render on a disposable growth partition."""
import asyncio

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, begin

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


def test_delayed_message_owner(world):
    from test_r2c_lease_boundary import RESULTS, slow

    w = begin(world)
    for case, expected in RESULTS.items():
        assert asyncio.run(slow(w, ONE, case)) == expected


def test_a_different_process_saw_the_hint_while_the_save_was_committing(world):
    from multiprocessing import get_context
    from test_makina_r2b_bond import opening, query
    from test_makina_r2c_delivery import _worker
    from test_r2c_lease_boundary import name_race
    from taiko_bot.makina.reward_weeks import WEEK, week_start

    w = begin(world)
    opening(w, week_start(w.now) - 4 * WEEK, bond=8)
    ctx = get_context('fork')
    start, release, outcomes = ctx.Event(), ctx.Event(), ctx.Queue()
    view = ctx.Process(target=_worker, args=(w, 'makina 称呼', 'view-name', start, release, outcomes))

    def acknowledge_view():
        assert query(w, "SELECT value FROM makina_setting WHERE name='nickname'") == [('小夏',)]
        release.set()
        assert outcomes.get(timeout=20)[:2] == (view.pid, 1)

    view.start()
    try:
        assert start.wait(25)
        assert '记住啦' in name_race(w, acknowledge_view)
    finally:
        release.set()
        view.join(10)
        if view.is_alive():
            view.kill()
            view.join()
        outcomes.close()
        outcomes.join_thread()
    assert view.exitcode == 0
    assert query(w, "SELECT value FROM makina_setting WHERE name='nickname'") == [('小夏',)]


def _slow_renderer(w, ready, finish, outcomes):
    import os
    from test_makina_r2c_delivery import _ask
    from taiko_bot.makina import visits

    calls = []

    async def render(_reply, verify):
        ready.set()
        assert finish.wait(30)
        w.now += visits.LEASE + 2
        verify()
        calls.append(True)

    assert _ask(w, 'makina', 'slow', render)
    outcomes.put((os.getpid(), len(calls)))


def test_old_process_cannot_send_after_another_completed_the_read(world):
    import os
    from multiprocessing import get_context
    from test_makina_r2c_delivery import _ask
    from taiko_bot.makina import visits
    from taiko_bot.makina.release_calendar import ANCHOR

    w = world()
    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    context = get_context('fork')
    ready, finish, outcomes = context.Event(), context.Event(), context.Queue()
    slow = context.Process(target=_slow_renderer, args=(w, ready, finish, outcomes))
    sent = []

    async def fresh(_reply, verify):
        verify()
        sent.append(os.getpid())

    slow.start()
    try:
        assert ready.wait(25)
        w.now += visits.LEASE + 1
        assert _ask(w, 'makina', 'slow', fresh)
        finish.set()
        assert outcomes.get(timeout=25) == (slow.pid, 0)
        assert sent == [os.getpid()]
    finally:
        finish.set()
        slow.join(10)
        if slow.is_alive():
            slow.kill()
            slow.join()
        outcomes.close()
        outcomes.join_thread()
    assert slow.exitcode == 0
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute("SELECT count(*) FROM makina_visit WHERE request_key='slow'").fetchone()[0] == 1
        assert tx.execute('SELECT count(*) FROM makina_send_intent').fetchone()[0] == 0
