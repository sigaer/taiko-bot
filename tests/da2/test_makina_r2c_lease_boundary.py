"""Replay the last check after a slow render on a disposable growth partition."""
import asyncio

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, begin

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


def test_mutation_uses_its_own_commit_for_the_reply(world):
    from test_makina_r2b_bond import opening
    from test_r2c_action_snapshot import check_actions
    from taiko_bot.makina.reward_weeks import WEEK, week_start

    w = begin(world)
    opening(w, week_start(w.now) - 4 * WEEK, bond=8, sand=5000)
    check_actions(w)


def test_cancelled_or_replaced_before_transport(world):
    from test_r2c_action_snapshot import check_previews

    check_previews(begin(world))


def test_typed_share_cannot_confirm_or_cancel_a_later_preview(world):
    from test_r2c_action_snapshot import check_typed_shares

    check_typed_shares(begin(world))


def test_waiting_writer_cannot_reopen_last_week(world):
    from test_r2c_action_snapshot import check_week_race

    check_week_race(begin(world))


def _delayed_quote(w, ready, finish, outcomes):
    from contextlib import contextmanager
    from test_r2c_action_snapshot import submit

    transaction = w.engine.ledger.transaction

    @contextmanager
    def pause(**options):
        with transaction(**options) as tx:
            yield tx
        if not options.get('receipt'):
            ready.set()
            assert finish.wait(30)

    w.engine.ledger.transaction = pause
    reply = submit(w, '商品 300', 'quote-first')
    from legacy_buttons import old_actions
    assert 'makina 兑换 300' not in reply.text and '核对' in reply.text
    outcomes.put((reply.text, old_actions(w, reply, conversation='first')['确认兑换']))


def test_delayed_quote_after_a_purchase_in_another_process(world, db):
    from multiprocessing import get_context
    from test_makina_r2b_bond import opening, query
    from test_r2c_action_snapshot import submit
    from taiko_bot.makina.reward_weeks import WEEK, week_start

    w = begin(world)
    opening(w, week_start(w.now) - 4 * WEEK, sand=5000)
    conn, run = db
    ctx = get_context('fork')
    ready, finish, outcomes = ctx.Event(), ctx.Event(), ctx.Queue()
    quote = ctx.Process(target=_delayed_quote, args=(w, ready, finish, outcomes))
    quote.start()
    try:
        assert ready.wait(25)
        with conn, conn.cursor() as cur:
            cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))', (f'{run}/growth-ledger/',))
            assert cur.fetchone() == (True,)
        receipt = submit(w, '兑换 300', 'buy-other', room='second')
        assert '兑换成功' in receipt.text and '还剩 2960 星砂' in receipt.text
        finish.set()
        text, button = outcomes.get(timeout=25)
    finally:
        finish.set()
        quote.join(10)
        if quote.is_alive():
            quote.kill()
            quote.join()
        outcomes.close()
        outcomes.join_thread()
    assert quote.exitcode == 0
    assert '已有 0/6 件' in text and '可用星砂\n5000' in text
    assert button.startswith('makina 兑换 300 ~')
    stale = submit(w, button.removeprefix('makina '), 'old-button')
    assert '失效' in stale.text and not stale.card
    assert submit(w, '商品 300', 'quote-first') is None
    assert query(w, 'SELECT count(*), sum(price) FROM purchase') == [(6, 2040)]
    assert not query(w, 'SELECT 1 FROM purchase_quote')
    assert not query(w, 'SELECT 1 FROM makina_send_intent')


def test_delayed_message_owner(world):
    from test_r2c_lease_boundary import RESULTS, slow

    w = begin(world)
    for case, expected in RESULTS.items():
        assert asyncio.run(slow(w, ONE, case)) == expected


@pytest.mark.parametrize('renew', [True, False])
def test_message_and_celebration_keep_the_same_owner(world, renew):
    from test_r2c_lease_boundary import two_messages

    asyncio.run(two_messages(world(), renew=renew))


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
