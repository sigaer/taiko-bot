"""Only the run lock, before any business code, is eligible for a fresh lease."""
from contextlib import contextmanager
from unittest.mock import Mock
from uuid import uuid4

from psycopg2.errors import LockNotAvailable
import pytest

from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, begin, bind, sql


@pytest.mark.parametrize('when', ('entry', 'business', 'commit', 'rollback'))
def test_no_retry_for_another_lock_or_ambiguous_commit(when, monkeypatch):
    from da2 import growth

    monkeypatch.setenv('TAIKO_DA2_RUN_ID', str(uuid4()))
    attempts, work, check = Mock(), Mock(), Mock()
    expected = LockNotAvailable(when)

    @contextmanager
    def transaction(domain, *, readonly):
        attempts()
        if when == 'entry':
            raise expected
        cursor = Mock()
        if when == 'rollback':
            cursor.execute.side_effect = LockNotAvailable('acquire')
        try:
            yield cursor
        finally:
            if when in ('commit', 'rollback'):
                raise expected

    with pytest.raises(LockNotAvailable) as failure:
        with growth.ledger(writer=transaction, before_retry=check):
            work()
            if when == 'business':
                raise expected
    assert failure.value is expected
    attempts.assert_called_once()
    check.assert_not_called()
    assert work.call_count == int(when in ('business', 'commit'))


@pytest.fixture
def locked(world, db, monkeypatch):
    from da2 import growth

    w = begin(world)
    blocker, run = db
    opened = []
    original = growth.session

    @contextmanager
    def bounded(domain, *, readonly):
        with original(domain, readonly=readonly) as cur:
            if not readonly:
                opened.append(cur.connection)
                cur.execute("SET LOCAL lock_timeout='50ms'")
            yield cur

    monkeypatch.setattr(growth, 'session', bounded)
    with blocker.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (f'{run}/growth-ledger/',))
    try:
        yield w, blocker, opened
    finally:
        blocker.rollback()


@pytest.mark.usefixtures('score_contracts', 'empty_score_database')
class TestContendedLedger:
    def test_claim_rechecks_without_old_lease_and_starts_at_actual_lock_time(self, locked):
        from taiko_bot.makina import visits

        w, blocker, opened = locked
        clock = [w.now]

        def unblock():
            assert len(opened) == 1 and opened[0].closed
            blocker.rollback()
            clock[0] += 7
            grant.verify()

        with w.fx.reader.grant(ONE, delivery=True) as grant:
            claim = visits.claim(w.engine.ledger, grant.player_id, (), 'retry', lambda: clock[0],
                                 request='msg', recheck=unblock)
            assert claim == visits.Claim('claimed', w.now + 7, (visits._message_key('msg'),))
        assert len(opened) == 2 and opened[1].closed
        assert sql(w, 'SELECT attempt,claimed_at FROM makina_send_intent') == [('retry', w.now + 7)]

    def test_bound_and_no_second_retry_loop_for_ack(self, locked):
        w, blocker, opened = locked
        check = Mock()
        with pytest.raises(LockNotAvailable) as failure:
            with w.engine.ledger.transaction(recheck=check):
                pytest.fail('entered blocked transaction')
        assert failure.value.pgcode == '55P03'
        assert len(opened) == 3 and check.call_count == 2
        with pytest.raises(LockNotAvailable):
            with w.engine.ledger.transaction(receipt=True):
                pytest.fail('entered blocked receipt')
        assert len(opened) == 4 and all(conn.closed for conn in opened)
        blocker.rollback()
        with w.engine.ledger.transaction() as tx:
            assert tx.execute('SELECT 1').fetchone()[0] == 1

    def test_revoke_during_wait_cannot_enter_work(self, locked):
        from taiko_bot.makina.native import NativeReadError

        w, blocker, opened = locked

        def revoke():
            blocker.rollback()
            bind(w, ONE, 'remove')
            grant.verify()

        with pytest.raises(NativeReadError):
            with w.fx.reader.grant(ONE, delivery=True) as grant:
                with w.engine.ledger.transaction(recheck=revoke):
                    pytest.fail('reopened with a revoked grant')
        assert len(opened) == 1 and opened[0].closed
        assert not sql(w, 'SELECT 1 FROM makina_send_intent')
