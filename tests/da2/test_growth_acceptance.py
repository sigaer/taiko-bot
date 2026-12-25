"""Synthetic source snapshots for the promoted-run QA command."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from test_growth_postgres import db, execute

pytestmark = [
    pytest.mark.usefixtures("score_contracts"),
    pytest.mark.skipif(not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster'),
]


@pytest.mark.parametrize('spare', [False, True])
def test_promoted_run_aggregate_checks_and_disposable_replays(db, tmp_path, monkeypatch, spare):
    from da2.check_growth import check
    from da2.engine import Engine
    from da2.growth import ledger
    from da2.growth_ledger import import_ledger, promote_ledger
    from da2.growth_promote import promote
    from da2.relations import import_shard
    from da2.shards import export_shard
    from taiko_store.publication import PublicationStore

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / 'packages/taiko-application/src'))
    monkeypatch.syspath_prepend(str(root / 'tests/makina'))
    from experience import World

    original_pool = World.pool
    monkeypatch.setattr(World, 'pool', staticmethod(
        lambda *args: [dict(card, status='qa', currentScore=820000) for card in original_pool(*args)]))
    w = World(tmp_path, spare=spare)
    assert execute(w)['settled'] == 0
    w.play()
    with PublicationStore(w.fx.userdata, w.fx.player).exclusive() as source:
        source.collect()
        evidence = source.base / 'practice-evidence.sqlite3'
    assert execute(w)['settled'] > 0
    if not spare:
        # 35 star sand buys the 30-sand title added in 0.48.22. Spend it through
        # the real purchase, so nothing on sale is affordable any more.
        assert execute(w, verb='quote', mission_id=23)['collection_outcome'] == 'confirm'
        assert execute(w, verb='purchase', mission_id=23)['collection_outcome'] == 'purchased'
    conn, target = db
    inputs = {'portfolio': w.fx.store.path, 'practice': evidence}
    runs = {}
    for family, path in inputs.items():
        engine = Engine(conn, 'portfolio' if family == 'portfolio' else 'score', 'qa', str(uuid4()), '1')
        assert import_shard(engine, export_shard(path, family, w.fx.player)) == 'verified'
        runs[family + '_run'] = engine.run
        if family == 'portfolio':
            empty = tmp_path / 'empty'
            empty.touch()
            assert import_shard(engine, export_shard(empty, family, 'empty')) == 'verified'
    engine = Engine(conn, 'growth', 'qa', str(uuid4()), '1')
    assert import_ledger(engine, w.path) == 'verified'
    runs['ledger_run'] = engine.run
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', target)
    monkeypatch.setattr(sqlite3, 'connect', lambda *a, **k: pytest.fail('legacy SQLite'))
    # Archived practice evidence only belongs to a live source on the target.
    with PublicationStore(tmp_path / 'target', w.fx.player).exclusive() as source:
        source.commit({'current': b'{"profile":{},"songs":[]}'})
    for family in inputs:
        promote(conn, family, runs[family+'_run'], w.fx.player)
    promote(conn, 'portfolio', runs['portfolio_run'], 'empty')
    promote_ledger(conn, engine.run)
    report = check(**runs)
    assert report['passed'], report
    assert report['portfolio']['business_partitions'] == 2
    assert report['portfolio']['without_batches'] == 1
    assert report['practice']['receipt_replays'] == 2
    assert report['growth']['matched_deliveries'] == 1
    assert report['isolated_writes']['delivery_retries'] == 2
    assert report['isolated_writes']['late_claims'] == (14 if spare else 9)
    assert report['isolated_writes']['reward_retries'] == (28 if spare else 18)
    if spare:
        assert report['isolated_writes']['nonzero_purchases'] == 1
        assert report['isolated_writes']['purchase_duplicate_rejections'] == 2
        assert report['isolated_writes']['equipped_entitlements'] == 1
    else:
        assert report['isolated_writes']['purchase_skipped_no_eligible_buyer'] == 1
    assert report['isolated_writes']['saved_preferences'] == 1
    assert report['isolated_writes']['reward_rollbacks'] == 1
    assert os.environ['TAIKO_DA2_RUN_ID'] == target
    args = [sys.executable, '-m', 'da2.check_growth', '--read-only']
    for key, value in runs.items():
        args += ['--' + key.replace('_', '-'), str(value)]
    process = subprocess.run(args, capture_output=True, text=True, timeout=45)
    assert process.returncode == 0, process.stdout
    assert w.fx.player not in process.stdout and w.fx.actor not in process.stdout
    result = json.loads(process.stdout)
    assert result.pop('denied_attempts') == {}
    assert dict(result, isolated_writes=report['isolated_writes']) == report
    # Drift only this disposable test fixture after all successful read checks.
    with ledger() as tx:
        tx.execute('UPDATE profile SET sand=sand+1')
    drifted = check(**runs, read_only=True)
    assert not drifted['passed']
    assert drifted['errors'] == {'growth.ledger_projection': 1}
