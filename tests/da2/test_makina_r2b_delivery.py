"""Send intents on PostgreSQL: exclusive claims, no transaction across the send, additive migration."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
from unittest.mock import patch
from uuid import uuid4
from weakref import WeakValueDictionary

import pytest
from test_growth_postgres import db, world  # noqa: F401 - isolated runtime fixtures
from test_makina_r2_migration import previous_growth_db  # noqa: F401

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def test_concurrent_claims_have_one_owner_and_stay_in_their_run(db, tmp_path, monkeypatch):  # noqa: F811
    from da2.runtime import activate
    from taiko_bot.makina import visits
    from taiko_bot.makina.ledger import Ledger

    conn, run = db
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    ledger, events = Ledger(tmp_path / 'unmounted.sqlite3'), ('goal/1', 'anchor/2')
    with ledger.transaction() as tx:
        tx.execute("INSERT INTO player VALUES('synthetic',1,'{}','{}')")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda n: visits.claim(ledger, 'synthetic', events[n % 2:], f'try{n}', lambda: 100),
                                range(4)))
    # Overlapping sets of events: any pair that shares one excludes the other.
    assert [r.status for r in results].count('claimed') == 1
    assert [r.status for r in results].count('busy') == 3
    assert {r.at for r in results} == {100}

    def rows():
        with ledger.snapshot() as tx:
            return tx.execute('SELECT DISTINCT attempt,claimed_at,state FROM makina_send_intent').fetchall()

    owner = rows()[0][0]
    late = visits.claim(ledger, 'synthetic', events, 'late', lambda: 100 + visits.LEASE)
    assert late == visits.Claim('claimed', 100 + visits.LEASE, events)
    visits.release(ledger, 'synthetic', owner)
    assert ('late', 100 + visits.LEASE, 'sending') in rows()
    waiting = visits.claim(ledger, 'synthetic', events, 'waiting', lambda: 101 + visits.LEASE, expired_by=100)
    assert waiting.status == 'busy'  # a timeout for the original owner cannot supersede its successor
    visits.release(ledger, 'synthetic', 'late')
    assert ('late', 100 + visits.LEASE, 'unknown') in rows()
    later = 101 + visits.LEASE + visits.KEEP_INTENT
    fresh = visits.claim(ledger, 'synthetic', ('weekly/1',), 'new', lambda: later)
    assert fresh == visits.Claim('claimed', later, ('weekly/1',))
    assert [row[0] for row in rows()] == ['new']
    other = str(uuid4())
    activate(conn, 'growth', other)
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', other)
    assert rows() == [] and not ledger.path.exists()


def test_two_processes_on_postgres_celebrate_once_without_an_open_transaction(world, db):  # noqa: F811
    from taiko_bot.makina import service

    w = world()
    conn, run = db

    async def scenario():
        texts, sending, finish = {}, asyncio.Event(), asyncio.Event()

        def reply(key, wait=False):
            async def receive(body, verify, **options):
                texts[key] = body
                if wait:
                    sending.set()
                    await finish.wait()
            return asyncio.create_task(service.handle_text(
                w.fx.actor, 'makina', w.fx.reader, w.engine, receive, request_key=key, clock=lambda: w.now))

        await reply('home')
        w.play()
        first = reply('a', wait=True)
        await asyncio.wait_for(sending.wait(), 20)
        with conn, conn.cursor() as cur:
            # The run-wide growth writer lock is free while the network send is in flight.
            cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))', (f'{run}/growth-ledger/',))
            assert cur.fetchone() == (True,)
        with patch.multiple(service, _PLAYER_LOCKS=WeakValueDictionary(), _ACTOR_LOCKS=WeakValueDictionary()):
            second = reply('b')
            await asyncio.sleep(.6)
            assert 'b' not in texts
            finish.set()
            await asyncio.wait_for(asyncio.gather(first, second), 20)
        return texts

    asyncio.run(scenario())
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute("SELECT count(*) FROM makina_visit WHERE request_key IN ('a','b')").fetchone() == (2,)
        assert not tx.execute('SELECT 1 FROM makina_send_intent').fetchone()
        anchors = tx.execute("SELECT request_key,count(*) FROM makina_visit_event WHERE event_key LIKE ? "
                             'GROUP BY request_key ORDER BY request_key', ('anchor/%',)).fetchall()
        copies = dict(tx.execute("SELECT request_key,reference FROM makina_visit WHERE request_key IN ('a','b')"))
    # Nine charts were played, so the second reply tells a different one.
    assert anchors == [('a', 1), ('b', 1)] and copies['a'] != copies['b']


def test_upgrade_failure_and_rollback_keep_earlier_receipts(previous_growth_db, monkeypatch, tmp_path):  # noqa: F811
    from da2.db import SQL, install
    from da2.growth import ledger
    from da2.runtime import activate

    conn, run = previous_growth_db, str(uuid4())
    before = tmp_path / 'before'
    before.mkdir()
    scripts = sorted(SQL.glob('growth*.sql'))
    for path in scripts:
        if path.name < 'growth_008.sql':
            (before / path.name).write_bytes(path.read_bytes())
    install(conn, 'growth', before / 'growth.sql')
    activate(conn, 'growth', run)
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    with ledger() as tx:
        tx.execute("INSERT INTO player VALUES('synthetic',1,'{}','{}')")
        tx.execute("INSERT INTO makina_visit(player,request_key,delivered_at,page) VALUES('synthetic','old',5,'主页')")

    def state():
        with conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('growth.makina_send_intent') IS NOT NULL,max(version) FROM growth.schema_history")
            table, version = cur.fetchone()
            cur.execute('SELECT schema_version FROM growth.migration_run WHERE run_id=%s', (run,))
            runtime = cur.fetchone()[0]
        with ledger(readonly=True) as tx:
            assert tx.execute('SELECT id,request_key FROM makina_visit').fetchall() == [(1, 'old')]
        return table, version, runtime

    assert state() == (False, 7, 7)
    broken = tmp_path / 'broken'
    broken.mkdir()
    for path in before.iterdir():
        (broken / path.name).write_bytes(path.read_bytes())
    (broken / 'growth_008.sql').write_text((SQL / 'growth_008.sql').read_text() + 'SELECT 1/0;')
    with pytest.raises(Exception, match='division by zero'):
        install(conn, 'growth', broken / 'growth.sql')
    assert state() == (False, 7, 7)

    after = tmp_path / 'after'
    after.mkdir()
    for path in scripts:
        if path.name <= 'growth_008.sql':
            (after / path.name).write_bytes(path.read_bytes())
    install(conn, 'growth', after / 'growth.sql')
    assert state() == (True, 8, 8)
    # The documented manual rollback. Only undelivered reservations are lost.
    with conn, conn.cursor() as cur:
        cur.execute('DROP TABLE growth.makina_send_intent')
        cur.execute('UPDATE growth.migration_run SET schema_version=7 WHERE schema_version=8')
        cur.execute('DELETE FROM growth.schema_history WHERE version=8')
    install(conn, 'growth', before / 'growth.sql')
    assert state() == (False, 7, 7)
    install(conn, 'growth', after / 'growth.sql')
    assert state() == (True, 8, 8)
