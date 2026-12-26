"""Additive R2 ledger imports and atomic, run-scoped delivery receipts on disposable PostgreSQL."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from test_growth_postgres import db  # noqa: F401 - isolated runtime fixture

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


@pytest.mark.parametrize('legacy', [True, False])
def test_snapshot_table_set_and_ack_high_water(db, tmp_path, monkeypatch, legacy):  # noqa: F811
    from da2.check_growth import check
    from da2.engine import Engine
    from da2.growth_ledger import R2B_TABLES, R2C_TABLES, import_ledger, promote_ledger
    from taiko_bot.makina import visits

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / 'packages/taiko-application/src'))
    monkeypatch.syspath_prepend(str(root / 'tests/makina'))
    from experience import World

    w = World(tmp_path)
    asyncio.run(w.command('makina'))
    w.play()
    asyncio.run(w.command('makina 结算'))
    player, ledger = w.fx.player, w.engine.ledger
    balances = w.engine.rebuild(player)
    conn, run = db

    def source():
        return Engine(conn, 'growth', 'qa', str(uuid4()), 'ledger-v1')

    if legacy:
        # Construct the pre-R2 table set without changing a single settlement row.
        with closing(sqlite3.connect(w.path)) as tx:
            tx.execute('PRAGMA foreign_keys = ON')
            for table in (*R2C_TABLES, *R2B_TABLES):
                tx.execute('DROP TABLE ' + table)
            tx.execute('DROP TABLE makina_visit_event')
            tx.commit()
        assert import_ledger(source(), w.path) == 'failed'
        with closing(sqlite3.connect(w.path)) as tx:
            tx.execute('DROP TABLE makina_visit')
            tx.execute('DROP TABLE makina_goal_hint')
            tx.commit()
    with closing(sqlite3.connect(w.path)) as tx:
        tables = {row[0] for row in tx.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if not row[0].startswith('sqlite_')}
        events = [] if legacy else [tuple(row) for row in tx.execute(
            'SELECT event_key,request_key FROM makina_visit_event ORDER BY event_key')]
        high = 0 if legacy else tx.execute('SELECT max(id) FROM makina_visit').fetchone()[0]
    if not legacy:
        assert high == 2 and events
    digest = sha256(w.path.read_bytes()).hexdigest()
    src = source()
    assert import_ledger(src, w.path, expected_hash=digest) == 'verified'
    assert sha256(w.path.read_bytes()).hexdigest() == digest
    w.path.rename(w.path.with_suffix('.hidden'))
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    result = promote_ledger(conn, src.run)
    assert result['source_sha256'] == digest and not result['resumed']
    assert promote_ledger(conn, src.run) == dict(result, resumed=True)
    report = check(ledger_run=src.run, read_only=True)
    assert report['passed'], report['errors']
    assert report['growth']['verified_tables'] == len(tables)
    assert report['growth']['verified_rows'] == result['rows']
    # Exercise the growth replay and entitlement checks on independent
    # run ids. A frozen ledger migration never needs to reseed a score source.
    replay = check(ledger_run=src.run)
    assert replay['passed'], replay['errors']
    trials = replay['isolated_writes']
    assert trials['reward_retries'] == 18 and trials['reward_rollbacks'] == 1
    assert trials['purchase_duplicate_rejections'] == 2
    assert trials['nonzero_purchases'] == trials['equipped_entitlements'] == 1
    assert os.environ['TAIKO_DA2_RUN_ID'] == run
    with ledger.snapshot() as tx:
        assert tx.execute('SELECT count(*) FROM makina_visit').fetchone() == (high,)
        assert tx.execute('SELECT event_key,request_key FROM makina_visit_event ORDER BY event_key').fetchall() == events
        assert bool(tx.execute('SELECT 1 FROM makina_goal_hint').fetchone()) is (not legacy)
    assert visits.held_sheet(ledger, player, 'held', w.now, lambda: None)
    assert not visits.held_sheet(ledger, player, 'held', w.now, lambda: None)
    with ledger.snapshot() as tx:
        assert tx.execute("SELECT id,kind FROM makina_visit WHERE request_key='held'").fetchone() == (
            high + 1, 'held_sheet')
    assert w.engine.rebuild(player) == balances
    if not legacy:
        assert check(ledger_run=src.run, read_only=True)['errors'] == {'growth.ledger_projection': 1}


def test_ack_atomicity_concurrent_retries_and_scope(db, tmp_path, monkeypatch):  # noqa: F811
    from psycopg2.errors import InsufficientPrivilege
    from da2.runtime import activate
    from taiko_bot.makina.ledger import Ledger
    from taiko_bot.makina.visits import Receipt, acknowledge

    conn, run = db
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    ledger = Ledger(tmp_path / 'unmounted.sqlite3')
    player = 'synthetic'
    with ledger.transaction() as tx:
        tx.execute('INSERT INTO player VALUES(?,?,?,?)', (player, 1, '{}', '{}'))
    receipt = Receipt('主页', events=('goal/1', 'anchor/2'))
    grant = SimpleNamespace(player_id=player, source='unknown',
                            verify=Mock(side_effect=[None, PermissionError('binding changed')]))
    # The second check fails after inserting both the visit and its event aliases.
    with pytest.raises(PermissionError):
        acknowledge(ledger, grant, receipt, 'same', 100)
    with ledger.snapshot() as tx:
        assert not tx.execute('SELECT 1 FROM makina_visit').fetchone()
        assert not tx.execute('SELECT 1 FROM makina_visit_event').fetchone()
    grant.verify = lambda: None
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(acknowledge, ledger, grant, receipt, 'same', 101) for _ in range(2)]
        assert sorted(attempt.result() for attempt in attempts) == [False, True]
    assert acknowledge(ledger, grant, receipt, 'another', 102)
    with ledger.snapshot() as tx:
        assert tx.execute('SELECT count(*) FROM makina_visit').fetchone() == (2,)
        assert tx.execute('SELECT event_key,request_key FROM makina_visit_event ORDER BY event_key').fetchall() == [
            ('anchor/2', 'same'), ('goal/1', 'same')]
    with pytest.raises(InsufficientPrivilege), ledger.transaction() as tx:
        tx.execute("UPDATE makina_visit SET kind='unidentified'")
    with pytest.raises(InsufficientPrivilege), ledger.transaction() as tx:
        tx.execute('DELETE FROM makina_visit_event')
    other = str(uuid4())
    activate(conn, 'growth', other)
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', other)
    with ledger.snapshot() as tx:
        assert not tx.execute('SELECT 1 FROM makina_visit').fetchone()
        assert not tx.execute('SELECT 1 FROM makina_visit_event').fetchone()
    assert not ledger.path.exists()


@pytest.fixture
def previous_growth_db(tmp_path, monkeypatch):
    """Use the lab connection guard and never downgrade the database shared by other tests."""
    from da2.db import SQL, install, laboratory

    for name in ('growth.sql', 'growth_003.sql', 'growth_004.sql', 'growth_005.sql'):
        (tmp_path / name).write_bytes((SQL / name).read_bytes())
    name = 'da2_growth_' + uuid4().hex + '_test'
    with laboratory() as admin, admin.cursor() as cur:
        admin.autocommit = True
        cur.execute("SELECT 1 FROM pg_database WHERE datname='taiko_da2'")
        if cur.fetchone():
            raise RuntimeError('refusing a cluster that holds taiko_da2')
        cur.execute(f'CREATE DATABASE "{name}"')
        try:
            monkeypatch.setenv('DA2_TEST_DB', name)
            with laboratory() as conn:
                install(conn, 'growth', tmp_path / 'growth.sql')
                yield conn
        finally:
            cur.execute(f'DROP DATABASE "{name}"')


def test_additive_upgrade_keeps_existing_targets_and_archived_input(previous_growth_db, monkeypatch):
    from da2.db import SQL, install
    from da2.engine import Engine
    from da2.growth import ledger
    from da2.runtime import activate
    from taiko_bot.makina.goal_shortlist import read

    conn, run = previous_growth_db, str(uuid4())
    activate(conn, 'growth', run)
    archived = Engine(conn, 'growth', 'qa', str(uuid4()), 'ledger-v1')
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    with ledger() as tx:
        tx.execute("INSERT INTO player VALUES('synthetic',1,'{}','{}')")
        tx.execute("INSERT INTO practice_target(id,player,goal_key,spec,status,created_at) "
                   "VALUES(42,'synthetic','original','{}','accepted',1)")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT max(version),to_regclass('growth.makina_visit') FROM growth.schema_history")
        previous, visits = cur.fetchone()
        assert visits is None
    for _ in range(2):
        install(conn, 'growth', SQL / 'growth.sql')
    with conn, conn.cursor() as cur:
        cur.execute('SELECT max(version) FROM growth.schema_history')
        latest = cur.fetchone()[0]
        assert latest > previous
        cur.execute('SELECT schema_version FROM growth.migration_run WHERE run_id=%s', (run,))
        assert cur.fetchone() == (latest,)
        cur.execute('SELECT schema_version FROM growth.migration_run WHERE run_id=%s', (archived.run,))
        assert cur.fetchone() == (previous,)
    with ledger(readonly=True) as tx:
        assert tx.execute('SELECT id,status FROM practice_target').fetchall() == [(42, 'accepted')]
        assert read(tx, 'synthetic') == (42,)
        assert tx.execute('SELECT count(*) FROM makina_visit').fetchone() == (0,)
        assert tx.execute('SELECT count(*) FROM makina_visit_event').fetchone() == (0,)
