"""Business-entrypoint rehearsal with no SQLite, legacy binding or player files."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest

pytestmark = [pytest.mark.usefixtures("score_contracts"), pytest.mark.skipif(not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def _reject_legacy(*args, **kwargs):
    raise AssertionError('legacy business connection')


@pytest.fixture
def db(monkeypatch):
    from da2.db import SQL, install, laboratory
    from da2.runtime import activate
    from da2.growth_rules import FILES

    monkeypatch.delenv('TAIKO_DA2_RUN_ID', raising=False)
    run = str(uuid4())
    with laboratory() as conn:
        for domain in ('portfolio', 'principal', 'score', 'growth'):
            install(conn, domain, SQL / (domain + '.sql'))
            if domain == 'growth':
                source = Path(__file__).resolve().parents[2] / 'taiko_bot/makina'
                activate(conn, domain, run, rules={name: (source/name).read_bytes() for name in FILES})
            else:
                activate(conn, domain, run)
        # Unlike every run-scoped domain, da2_slim holds one score history per
        # account. Give each test its own unpublished source.
        with conn, conn.cursor() as cur:
            cur.execute("UPDATE da2_slim.score_source SET last_snapshot_key=NULL WHERE id='10001'")
            for table, column in (('chart_score', 'source_id'), ('score_snapshot', 'source_id'), ('score_source', 'id')):
                cur.execute(f"DELETE FROM da2_slim.{table} WHERE {column}='10001'")
            cur.execute("INSERT INTO da2_slim.score_source(id,kind,region) VALUES ('10001','real','cn')")
        from da2.control import seed
        from taiko_bot.services.sync_dispatch_targets import get_sync_targets
        seed(conn, run, 'fixture', '0.40.1', 10, 30, get_sync_targets())
        yield conn, run


def test_buffered_rows_preserve_names_and_domain_types(db, monkeypatch):
    from da2.growth import ledger

    monkeypatch.setenv('TAIKO_DA2_RUN_ID', db[1])
    with ledger(readonly=True) as tx:
        rows = tx.execute('SELECT i AS n,i+1 AS n,NULL AS missing FROM generate_series(1,3) i ORDER BY i')
        first = rows.fetchone()
        assert first.keys() == ('n', 'n', 'missing')
        assert first == (1, 2, None) and first['n'] == 1 and dict(first) == {'n': 1, 'missing': None}
        hidden = tx.execute("SELECT 'run' AS run_id,42 AS answer,'scope' AS scope_key,7 AS rowid").fetchone()
        assert hidden == (42,) and dict(hidden) == {'answer': 42}
        for extra in ('', ',1 AS rowid'):
            total = tx.execute('SELECT SUM(n::bigint) AS amount' + extra + ' FROM generate_series(1,3) n').fetchone()
            assert total == (6,) and type(total['amount']) is int
        assert rows.fetchall() == [(2, 3, None), (3, 4, None)] and rows.fetchone() is None


@pytest.fixture
def world(db, monkeypatch, tmp_path):
    from da2.catalog import FILES, seed
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / 'packages/taiko-application/src'))
    monkeypatch.syspath_prepend(str(root / 'tests/makina'))
    import test_native
    from experience import World

    def start(source='wahlap', *, catalog_size=30, self_selected=False, levels=None):
        conn, run = db
        stars = {f'level_{i}': (levels or {4: 6}).get(i, 0) for i in range(1, 6)}
        raw = [dict(id=i, song_name=f'合成曲 {i}', shelf_status=0, **stars) for i in range(1, catalog_size + 1)]
        catalog = json.dumps([test_native.merged_song(row) for row in raw]).encode()
        seed(conn, run, dict(zip(FILES, (catalog, json.dumps(raw).encode(), b'{"songs":{},"const_table":{}}',
                                         b'[]', b'id,title,level\n'), strict=True)))
        monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
        monkeypatch.setattr(sqlite3, 'connect', _reject_legacy)
        monkeypatch.setattr(test_native, '_Connection', _reject_legacy)
        mutate_bot_binding('onebot_v11:100000', 'upsert', value='10001', source=source,
                           connection_factory=_reject_legacy)
        w = World(tmp_path, source=source, delivered=False, empty=self_selected)
        w.fx.songs.rename(tmp_path / 'hidden-catalog')
        if not self_selected:
            w.deliver()
        return w
    return start


def execute(w, **options):
    with w.fx.reader.grant(w.fx.actor) as grant:
        return w.engine.execute(grant, now=w.now, validate=options.pop('validate', grant.verify), **options)


def test_verified_shards_promote_once_without_sqlite(db, tmp_path, monkeypatch):
    from da2.engine import Engine
    from da2.growth import portfolio
    from da2.growth_promote import promote
    from da2.relations import import_shard
    from da2.shards import export_shard
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_store import practice_evidence
    from taiko_store.publication import PublicationStore
    from test_shards import portfolio as batches, practice

    conn, run = db
    scope = 'synthetic'
    versions = []
    for family, domain, path in [('portfolio', 'portfolio', batches(tmp_path, 1)),
                                 ('practice', 'score', practice(tmp_path / 'evidence'))]:
        part = export_shard(path, family, scope)
        engine = Engine(conn, domain, 'shards', str(uuid4()), 'raw-v1')
        assert import_shard(engine, part) == 'verified'
        versions.append((family, engine.run, part))
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    monkeypatch.setattr(sqlite3, 'connect', _reject_legacy)
    # Practice retention is scoped to a live source, including on a fresh database.
    with PublicationStore(tmp_path, scope).exclusive() as source:
        source.commit({'current': b'{"profile":{},"songs":[]}'})
    for family, migration, part in versions:
        result = promote(conn, family, migration, scope)
        assert result['logical_hash'] == part.digest
        assert result['rows'] == sum(map(len, part.tables.values()))
        assert not result['resumed']
        assert promote(conn, family, migration, scope) == dict(result, resumed=True)
        with pytest.raises(ValueError, match='verification'):
            promote(conn, family, migration, 'not-in-snapshot')
    store = BatchStore(tmp_path, scope)
    assert [row['actionId'] for row in store.events()] == ['a1', 'a0']
    assert store.held_receipt()['id'] == 2
    assert store.cursor() == (None, 'snap')
    assert not BatchStore(tmp_path, 'other').exists()
    with portfolio(scope) as tx:
        from taiko_bot.portfolio.sheet_history import save
        save(tx, '0', [], '2026-12-15')
    assert promote(conn, 'portfolio', versions[0][1], scope)['resumed']
    assert store.held_receipt()['id'] == 3
    source = PublicationStore(tmp_path, scope)
    with source.shared():
        result = practice_evidence.read(source, 0, None, 1, {'0'})
        assert result[0][0]['commitId'] == '1'


def test_viewer_tracks_only_the_last_acknowledged_sheet(world, monkeypatch):
    from experience import World
    from taiko_bot.portfolio.publications import catch_up
    from taiko_bot.portfolio.viewer_read import ViewerReader, ViewerReadError

    pool = World.pool
    def cards(*args, **kwargs):
        return [dict(a, status='待练习', currentScore=820000) for a in pool(*args, **kwargs)]
    monkeypatch.setattr(World, 'pool', staticmethod(cards))
    w = world()
    fx = w.fx
    bridge = ViewerReader(fx.batches, fx.userdata, fx.songs)
    def read(**kwargs):
        return bridge.read(fx.player, lambda: None, **kwargs)
    sheet = read()
    assert len(sheet.action_ids) == 9
    w.play()
    catch_up(fx.batches, fx.userdata, fx.songs, fx.player)
    events = fx.store.events()
    receipt = fx.store.held_receipt()
    current = read()
    assert current.source_sequence == sheet.source_sequence + 1
    assert current.source_publication_id == fx.publication['commitId']
    assert current.batch_id == sheet.batch_id and current.action_ids == sheet.action_ids
    changed = read(batch_id=sheet.batch_id, action_id='a2').card
    assert (changed.current_score, changed.target, changed.score_gap) == (970000, 900000, 0)
    assert changed.status == '已达成 · 金合格'
    with bridge.grant(fx.player, lambda: None) as grant:
        assert grant.includes(sheet.source_publication_id, sheet.source_sequence)
        assert not grant.includes('0' * 32, sheet.source_sequence)
        assert not grant.includes(sheet.source_publication_id, current.source_sequence)
    assert receipt == fx.store.held_receipt() and events == fx.store.events()
    w.play()
    # A second sync can commit before the first catch-up head is consumed.
    assert read().source_sequence == current.source_sequence + 1
    assert read().batch_id == sheet.batch_id
    catch_up(fx.batches, fx.userdata, fx.songs, fx.player)
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT count(*) FROM reward').fetchone() == (0,)
    # A generated batch is not a delivery. Switch only after the Bot acknowledges it.
    replacement = fx.offer(cards())
    assert replacement['batchId'] != sheet.batch_id and read().batch_id == sheet.batch_id
    fx.store.deliver(replacement['batchId'], ['a2'], record_sheet=True)
    assert list(read().action_ids) == ['a2']
    with pytest.raises(ViewerReadError) as exc:
        read(batch_id=sheet.batch_id, action_id='a2')
    assert exc.value.status == 404


def test_frozen_delivery_progress_and_cross_week_recovery(world):
    from taiko_bot.makina.engine import week_start
    from taiko_bot.portfolio.publications import catch_up
    from taiko_store.publication import PublicationStore
    from taiko_store import practice_evidence

    w = world()
    fx = w.fx
    store = fx.store
    held = store.held_sheet()
    assert len(held['displayActions']) == 9
    assert list(store.enrolled(fx.batches)) == [fx.player]
    assert fx.offer([])['batchId'] == held['batchId']
    assert store.held_sheet() == held
    events = store.events()
    store.deliver(held['batchId'], [a['actionId'] for a in held['displayActions']])
    assert store.events() == events
    assert execute(w)['settled'] == 0
    anchor = fx.publication
    w.now += 8 * 86400
    w.play()
    play_week = week_start(w.now)
    source = PublicationStore(fx.userdata, fx.player)
    with source.exclusive():
        source.collect()
        source.collect()
    with source.shared():
        result = practice_evidence.read(source, anchor['sequence'], anchor['commitId'], fx.publication['sequence'],
                                        {'song:2:course:4', 'song:4:course:4'})
        assert [r['song_no'] for r in result[0][1]['songs']] == [2, 4]
        assert practice_evidence.read(source, anchor['sequence'], 'wrong', fx.publication['sequence'], set()) is None
    assert catch_up(fx.batches, fx.userdata, fx.songs, fx.player) == (fx.publication['sequence'], fx.publication['commitId'])
    progress = store.events()
    assert len(progress) > len(events)
    catch_up(fx.batches, fx.userdata, fx.songs, fx.player)
    assert store.events() == progress
    fx.offer(w.pool())
    w.now += 7 * 86400
    calls = []

    def interrupted():
        calls.append(1)
        if len(calls) == 2:
            raise SystemExit('interrupted before commit')

    with pytest.raises(SystemExit):
        execute(w, validate=interrupted)
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT count(*) FROM reward').fetchone() == (0,)
        assert tx.execute('SELECT count(*) FROM practice_event').fetchone() == (0,)
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: execute(w)['settled'], range(2))) == [0, 9]
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT week,count(slot) FROM weekly_reward_opportunity GROUP BY week').fetchall() == [
            (play_week, 9)]
        rewards = tx.execute('SELECT * FROM reward ORDER BY id').fetchall()
        assert {r['week'] for r in rewards} == {play_week}
    assert execute(w, page_name='往期')['settled'] == 0
    with w.engine.ledger.snapshot() as tx:
        assert rewards == tx.execute('SELECT * FROM reward ORDER BY id').fetchall()
    assert not any(path.exists() for path in (fx.userdata, fx.batches, w.path.parent))


def test_goal_rewards_and_gold_upgrade_are_paid_once_on_postgres(world, monkeypatch):
    from experience import iso
    from taiko_bot.makina import goal_rewards
    from taiko_bot.makina.reward_weeks import week_start

    w = world()
    week = week_start(w.now)
    monkeypatch.setattr(goal_rewards, 'TABLES', ((week, goal_rewards.TABLES[0][1]),))
    execute(w)

    def play(score):
        w.now += 120
        for row in w.rows:
            if row['song_no'] in (2, 18):
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1, high_score=score,
                           update_datetime=iso(w.now - 20))
        w.publish(w.now - 5)
        w.fx.offer(w.pool())
        return execute(w, page_name='奖励')

    def paid():
        with w.engine.ledger.snapshot() as tx:
            return [tuple(row) for row in tx.execute(
                "SELECT kind,exp,sand FROM reward WHERE kind IN ('GoalReward','WeeklyExtra') ORDER BY id")]

    first = play(905000)
    assert sorted(paid()) == [('GoalReward', 6, 6), ('GoalReward', 20, 20), ('WeeklyExtra', 5, 5)]
    assert first['goal_bonus']['earned'] == 26 and first['goal_bonus']['extras'] == {'first_play'}
    assert {row['level'] for row in first['rewards'] if row['kind'] == 'GoalReward'} == {'growth', 'stretch'}
    second = play(941000)
    assert ('GoalReward', 4, 4) in paid() and second['goal_bonus']['earned'] == 30
    assert second['achievement_counts']['gold_pass'] == 2
    before = paid()
    execute(w)
    assert paid() == before


def test_hiroba_proof_and_binding_recheck(world):
    from taiko_bot.makina.native import NativeReadError
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    w = world('hiroba')
    assert execute(w)['settled'] == 0
    w.play()
    assert execute(w)['settled'] > 0
    with pytest.raises(NativeReadError):
        with w.fx.reader.grant(w.fx.actor) as grant:
            mutate_bot_binding(w.fx.actor, 'remove', value=w.fx.player, force_last=True, connection_factory=_reject_legacy)
            grant.verify()
    assert not w.path.parent.exists()


def test_superseded_hiroba_publication_keeps_its_own_proofs(world):
    from taiko_bot.makina.hiroba_receipts import read_proofs
    from taiko_store.publication import PublicationStore

    w = world('hiroba')
    fx = w.fx
    commit = fx.publication['commitId']
    store = PublicationStore(fx.userdata, fx.player)

    def proofs(change=lambda value: value):
        with store.shared():
            manifest = store.repository.receipt(commit)
            raw = json.loads(store.read_object(manifest['files']['current']))
        manifest['files']['current']['sha256'] = change(manifest['files']['current']['sha256'])
        charts = {f"song:{r['song_no']}:course:{r['level']}" for r in raw['songs']}
        return manifest, read_proofs(w.path.parent, fx.player, manifest, raw, {c: c for c in charts})

    live, before = proofs()
    assert before
    w.play()
    superseded, after = proofs()
    assert superseded['commitId'] == live['commitId'] and superseded['sequence'] == live['sequence']
    assert superseded['files']['current']['sha256'] != live['files']['current']['sha256']
    assert after == before
    # A digest never recorded for this commit, including the next head's, is refused.
    assert proofs(lambda _: '0' * 64)[1] == {}
    assert proofs(lambda _: fx.publication['files']['current']['sha256'])[1] == {}


def test_rules_cold_start_without_packaged_files(db, tmp_path, monkeypatch):
    import subprocess
    import sys

    from da2.growth_rules import FILES, seed
    conn, run = db
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    with pytest.raises(ValueError, match='immutable'):
        seed(conn, run, dict.fromkeys(FILES, b'{}'))
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run([sys.executable, '-B', '-c', '''
import sys
from pathlib import Path
def reject(event, args):
    if event == 'sqlite3.connect' or event == 'open' and str(args[0]).endswith('.json'):
        raise AssertionError('unexpected business file read')
sys.addaudithook(reject)
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.collection_catalog import TITLES, ACHIEVEMENTS
from taiko_bot.makina.adaptive import CONFIG
from taiko_bot.portfolio.service import _slot
engine = GrowthEngine(Path('unavailable'))
assert TITLES and ACHIEVEMENTS and CONFIG and engine.rules and engine.policy
for background in (False, True):
    with _slot(Path('missing'), background):
        pass
'''], cwd=tmp_path, env=dict(os.environ, PYTHONPATH=os.pathsep.join(
        (str(root), str(root / 'packages/taiko-application/src'), os.getenv('PYTHONPATH', '')))), timeout=30)
    assert result.returncode == 0


def test_makina_snapshot_promotes_known_balances_with_immutable_rewards(db, tmp_path, monkeypatch):
    from da2.engine import Engine
    from da2.growth_ledger import import_ledger, promote_ledger
    from psycopg2.errors import InsufficientPrivilege

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / 'packages/taiko-application/src'))
    monkeypatch.syspath_prepend(str(root / 'tests/makina'))
    from experience import World
    from taiko_bot.makina.ledger import activity

    w = World(tmp_path)
    execute(w)
    w.play()
    assert execute(w)['settled'] == 9
    expected = w.engine.rebuild(w.fx.player)
    with w.engine.ledger.snapshot() as tx:
        latest = tx.execute('SELECT MAX(id) FROM activity').fetchone()[0]
        week = tx.execute('SELECT week FROM cycle LIMIT 1').fetchone()[0]
    conn, run = db
    engine = Engine(conn, 'growth', 'makina', str(uuid4()), 'ledger-v1')
    assert import_ledger(engine, w.path) == 'verified'
    assert import_ledger(engine, w.path) == 'verified'
    w.path.rename(w.path.with_suffix('.hidden'))
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    monkeypatch.setattr(sqlite3, 'connect', _reject_legacy)
    result = promote_ledger(conn, engine.run)
    assert result['rows'] > 50 and not result['resumed']
    assert expected == w.engine.rebuild(w.fx.player)
    with w.engine.ledger.transaction() as tx:
        activity(tx, w.fx.player, week, 'Synthetic', w.now, 'qa', 'qa')
        assert tx.execute('SELECT MAX(id) FROM activity').fetchone()[0] == latest + 1
    assert promote_ledger(conn, engine.run) == dict(result, resumed=True)
    with pytest.raises(InsufficientPrivilege):
        with w.engine.ledger.transaction() as tx:
            tx.execute('DELETE FROM reward')
    assert expected == w.engine.rebuild(w.fx.player)


def test_reject_inconsistent_growth_snapshot_and_foreign_run(db, tmp_path, monkeypatch):
    from da2.engine import Engine
    from da2.growth_ledger import import_ledger, promote_ledger
    from taiko_bot.makina.continuous_schema import migrate_continuous
    from taiko_bot.makina.ledger import Ledger

    conn, run = db
    ledger = Ledger(tmp_path / 'growth.sqlite3')
    with ledger.transaction() as tx:
        migrate_continuous(tx)
        tx.execute('INSERT INTO player VALUES(?,?,?,?)', ('synthetic', 1, '{}', '{}'))
        tx.execute('INSERT INTO profile(player,sand) VALUES(?,?)', ('synthetic', 1))
    engine = Engine(conn, 'growth', 'makina', str(uuid4()), 'ledger-v1')
    assert import_ledger(engine, ledger.path) == 'quarantined'
    monkeypatch.setattr(sqlite3, 'connect', _reject_legacy)
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    with pytest.raises(ValueError, match='unverified'):
        promote_ledger(conn, engine.run)
    with ledger.snapshot() as tx:
        assert tx.execute('SELECT 1 FROM player').fetchone() is None
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', str(uuid4()))
    with pytest.raises(ValueError, match='inactive'):
        with ledger.transaction():
            pytest.fail('unregistered runtime')


def test_historical_sidecars_replay_exact_owner_and_reject_conflicts(db, tmp_path, monkeypatch):
    from hashlib import sha256

    from da2.engine import Engine
    from da2.growth_receipts import import_display, import_hiroba, promote_display, promote_hiroba
    from da2.growth_promote import promote
    from da2.relations import import_shard
    from da2.shards import export_shard
    from taiko_bot.makina.display_receipts import read_display
    from taiko_bot.makina.hiroba_receipts import read_proofs
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.outcomes import row_chart_id
    from taiko_store.publication import PublicationStore

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / 'packages/taiko-application/src'))
    monkeypatch.syspath_prepend(str(root / 'tests/makina'))
    from experience import World

    original = tmp_path / 'snapshot'
    original.mkdir(mode=0o700)
    w = World(original, source='hiroba')
    player = w.fx.player
    held = w.fx.store.held_sheet()
    batch, action = held['batchId'], held['displayActions'][0]['actionId']
    commit = w.fx.publication['commitId']
    display = w.path.parent / 'recommendation-displays' / digest([player, batch]) / (digest(action) + '.json')
    observed = w.path.parent / 'hiroba-observations' / digest(player) / (commit + '.json')
    legacy = PublicationStore(w.fx.userdata, player)
    with legacy.shared():
        current = legacy.reader().current_raw()
    card, proof = display.read_bytes(), observed.read_bytes()
    expected = json.loads(card)['action']
    conn, run = db

    def source(domain):
        return Engine(conn, domain, 'sidecars', str(uuid4()), '1')

    growth, score, portfolio = source('growth'), source('score'), source('portfolio')
    assert import_shard(portfolio, export_shard(w.fx.store.path, 'portfolio', player)) == 'verified'
    for _ in range(2):
        assert import_display(growth, display, player, batch, action, expected_sha256=sha256(card).hexdigest()) == 'verified'
        assert import_hiroba(score, observed, player, commit, expected_sha256=sha256(proof).hexdigest()) == 'verified'
    bad = source('score')
    assert import_hiroba(bad, observed, player, commit, expected_sha256='0'*64) == 'quarantined'
    assert import_display(source('growth'), display, player, 'wrong', action) == 'quarantined'
    assert import_hiroba(source('score'), observed, 'wrong', commit) == 'quarantined'

    modified = json.loads(card)
    modified['action']['goal'] += ' altered'
    display.write_text(json.dumps(modified))
    assert import_display(source('growth'), display, player, batch, action) == 'quarantined'
    modified['checksum'] = digest([digest(player), modified['action']])
    display.write_text(json.dumps(modified))
    forged = source('growth')
    assert import_display(forged, display, player, batch, action) == 'verified'

    modified = json.loads(proof)
    entry = next(iter(modified['charts'].values()))
    entry['row'] = '0' * 64
    observed.write_text(json.dumps(modified))
    altered = source('score')
    assert import_hiroba(altered, observed, player, commit) == 'verified'
    modified = json.loads(proof)
    entry = next(iter(modified['charts'].values()))
    entry['proof']['started_at'] = '2026-12-01T08:00:00+08:00'
    observed.write_text(json.dumps(modified))
    collision = source('score')
    assert import_hiroba(collision, observed, player, commit) == 'verified'
    link = tmp_path / 'indirect'
    link.symlink_to(observed)
    assert import_hiroba(source('score'), link, player, commit) == 'failed'

    original.rename(tmp_path / 'hidden')
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    monkeypatch.setattr(sqlite3, 'connect', _reject_legacy)
    with pytest.raises(ValueError, match='missing historical'):
        promote_display(conn, growth.run, player, batch, action)
    promote(conn, 'portfolio', portfolio.run, player)
    store = PublicationStore(w.fx.userdata, player)
    with store.exclusive():
        manifest = store.commit({'current': current}, transaction_id=commit)
        store.commit({'current': b'{"songs":[]}'})
    with pytest.raises(ValueError, match='unverified receipt'):
        promote_hiroba(conn, bad.run, store, commit)
    with pytest.raises(ValueError, match='frozen recommendation'):
        promote_display(conn, forged.run, player, batch, action)
    with pytest.raises(ValueError, match='changed Hiroba'):
        promote_hiroba(conn, altered.run, store, commit)
    assert read_display(w.path.parent, player, expected, action) is None
    for resumed in (False, True):
        d = promote_display(conn, growth.run, player, batch, action)
        h = promote_hiroba(conn, score.run, store, commit)
        assert d['resumed'] == h['resumed'] == resumed
        assert d['source_sha256'] == sha256(card).hexdigest()
        assert h['source_sha256'] == sha256(proof).hexdigest()
        assert d['projected_hash'] == digest(json.loads(card))
        assert h['projected_hash'] == digest(json.loads(proof))
    with pytest.raises(ValueError, match='conflicting immutable'):
        promote_hiroba(conn, collision.run, store, commit)
    assert read_display(w.path.parent, player, expected, action) == expected
    chart_ids = [row_chart_id(row) for row in json.loads(current)['songs']]
    replay = read_proofs(w.path.parent, player, manifest, json.loads(current), {cid: cid for cid in chart_ids})
    assert replay == {key: value['proof'] for key, value in json.loads(proof)['charts'].items()}
    assert not original.exists()


def test_postgres_monitor_notify_rollback_and_restart(world, monkeypatch):
    import asyncio
    from da2 import score_wakeup
    from taiko_bot.portfolio.monitor import PublicationMonitor
    from taiko_store import PublicationStore

    w = world()
    fx = w.fx
    source = PublicationStore(fx.userdata, fx.player)
    scans = []
    heads = score_wakeup._heads

    def observe():
        result = heads()
        scans.append(result)
        return result

    monkeypatch.setattr(score_wakeup, '_heads', observe)

    async def until(condition):
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(.01)

    async def simulate():
        monitor = PublicationMonitor(fx.batches, fx.userdata, fx.songs)
        assert monitor.lib is None
        await monitor.start()
        try:
            await until(lambda: scans and not monitor.tasks)
            before = len(scans)
            with pytest.raises(RuntimeError, match='interrupt'):
                with source.exclusive():
                    source.commit({'current': b'{"songs":[]}'})
                    raise RuntimeError('interrupt')
            await asyncio.sleep(.1)
            assert len(scans) == before and not monitor.queue.pending
            w.play()
            expected = fx.publication['sequence'], fx.publication['commitId']
            await until(lambda: fx.player in monitor.queue.pending)
            assert len(scans) > before
            assert monitor.queue.pending[fx.player].version == expected
            assert fx.store.pending_publication() == expected
        finally:
            await monitor.close()
        events = fx.store.events()
        reconnects = []

        async def interrupt_once(conn, schedule, retry):
            reconnects.append(conn)
            if len(reconnects) == 1:
                raise ConnectionError('listener disconnected')
            await listen(conn, schedule, retry)

        listen = score_wakeup._listen
        monkeypatch.setattr(score_wakeup, '_listen', interrupt_once)
        resumed = PublicationMonitor(fx.batches, fx.userdata, fx.songs)
        resumed.queue.retry_seconds = .05
        await resumed.start()
        try:
            await until(lambda: fx.player in resumed.queue.pending)
            assert resumed.queue.pending[fx.player].version == expected
            assert len(reconnects) == 2 and reconnects[0].closed
            assert fx.store.events() == events and resumed.fd == -1
        finally:
            await resumed.close()

    asyncio.run(simulate())


def test_earlier_practice_reconciles_the_same_memory_without_new_rewards(db, monkeypatch):
    from da2.growth import BusinessTransaction
    from da2.runtime import session
    from taiko_bot.makina import memories

    _, run = db
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
    monkeypatch.setattr(sqlite3, 'connect', _reject_legacy)
    with session('growth') as cur:
        tx = BusinessTransaction(cur, 'growth')
        tx.execute('INSERT INTO player(player,created_at,first_publication,last_publication) VALUES(?,?,?,?)',
                   ('synthetic', 1, '{}', '{}'))
        moment = memories.Moment(200, 'song:10:course:4')

        def practice_memories(_conn, player, _rules, needed, *, after=None):
            # This reconciliation explicitly requests the full late-evidence path.
            assert player == 'synthetic' and needed == ['practice'] and after is None
            return [('practice', moment)]

        monkeypatch.setattr(memories, 'practice_memories', practice_memories)
        assert memories.reconcile(tx, 'synthetic', {'practice': 1}, {}) == ['practice']
        for stamp in (100, None, None, 90, 90):
            moment = memories.Moment(stamp, 'song:10:course:4')
            assert memories.reconcile(tx, 'synthetic', {'practice': 1}, {}, new_evidence=True) == []
            assert [tuple(row) for row in memories.album(tx, 'synthetic')] == [('practice', stamp, moment.chart, '')]
        assert tx.execute('SELECT count(*) FROM reward').fetchone()[0] == 0


@pytest.mark.parametrize("interactive", (False, True))
def test_calculation_slot_holds_only_session_locks(db, monkeypatch, interactive):
    from da2.growth import calculation_slot

    conn, run = db
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)
    key = run + "/portfolio-worker"

    def slot_state():
        with conn, conn.cursor() as cur:
            cur.execute("""
                SELECT a.state, a.xact_start IS NULL
                FROM pg_locks l JOIN pg_stat_activity a USING (pid)
                WHERE l.locktype='advisory' AND l.granted AND l.objsubid=1
                  AND (l.classid::bigint << 32 | l.objid::bigint) = hashtextextended(%s,0)
                """, (key,))
            return cur.fetchall()

    with pytest.raises(RuntimeError, match="cancelled"):
        with calculation_slot(interactive, .01):
            assert slot_state() == [('idle', True)]
            raise RuntimeError("cancelled")
    assert slot_state() == []
    with calculation_slot(not interactive, .01):
        assert slot_state() == [('idle', True)]
    assert slot_state() == []
