"""Cold-start checks for the feature and routing PostgreSQL boundaries."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')


def _forbid(*args, **kwargs):
    raise AssertionError('legacy dispatch state accessed')


@pytest.fixture
def commands(monkeypatch, tmp_path):
    from da2.control_import import import_snapshot, promote
    from da2.control_switch import hashed
    from da2.db import install, laboratory, SQL
    from da2.engine import Engine
    from da2.runtime import activate

    monkeypatch.delenv('TAIKO_DA2_RUN_ID', raising=False)
    monkeypatch.setenv('TAIKO_BOT_ROOT', str(tmp_path))
    root = tmp_path / 'backup'
    root.mkdir()
    path = root / 'switch.db'
    now = time.time()
    with sqlite3.connect(path) as src:
        src.execute('CREATE TABLE feature_switch(group_id TEXT,feature TEXT,enabled INTEGER,updated_at INTEGER)')
        src.execute('CREATE TABLE handled_message(msg_id TEXT,created_at INTEGER)')
        src.executemany('INSERT INTO feature_switch VALUES(?,?,?,?)',
                        [('onebot_v11:123','taiko',1,7), ('123','taiko',0,7),
                         ('onebot_v11:'+'A'*32, 'taiko', 0, 3)])
        src.executemany('INSERT INTO handled_message VALUES(?,?)', [('active', int(now)), ('expired', 1)])
    delivery = root / 'delivery.sqlite3'
    with sqlite3.connect(delivery) as src:
        src.execute('CREATE TABLE delivery(key TEXT,created REAL)')
        src.execute('CREATE TABLE recent_game(key TEXT,role TEXT,updated REAL)')
        src.execute('INSERT INTO delivery VALUES(?,?)', (hashed('delivery'), now))
        src.executemany('INSERT INTO recent_game VALUES(?,?,?)',
                        [(hashed('scope'), 'maimai', now), (hashed('expired'), 'taiko', 1)])
    manifests = {'taiko': json.dumps({'rows': [dict(id='test', role='taiko')],
                                      'excluded_groups': [hashed('blocked')]}).encode()}
    with laboratory() as conn:
        install(conn, 'control', SQL/'control.sql')
        engine = Engine(conn, 'control', 'synthetic-dispatch', str(uuid4()), '1')
        for _ in range(2):
            assert import_snapshot(engine, path, b'{"bot":["123"]}', delivery, manifests) == 'verified'
        invalid = Engine(conn, 'control', 'synthetic-dispatch', str(uuid4()), '1')
        assert import_snapshot(invalid, path, b'{"bot":"bad"}') == 'quarantined'
        root.rename(tmp_path/'unmounted')
        monkeypatch.setattr(sqlite3, 'connect', _forbid)
        run = str(uuid4())
        activate(conn, 'control', run)
        monkeypatch.setenv('TAIKO_DA2_RUN_ID', run)
        with pytest.raises(ValueError, match='unverified'):
            promote(conn, invalid.run)
        result = promote(conn, engine.run)
        assert result['rows'] == dict(feature_switch=2, group_allow=1, message_claim=3, recent_game=2,
                                      route_manifest=1)
        assert not result['resumed']
        yield conn, run, engine.run
        assert not root.exists()


def test_switch_claims_whitelist_and_isolation(commands, monkeypatch, tmp_path):
    import nonebot
    from da2.control_import import promote
    from da2.runtime import activate, session

    try:
        nonebot.get_driver()
    except ValueError:
        nonebot.init(_env_file=str(tmp_path/'no-env-file'))
    from feature_handler import feature_handler as switch, bot_group_whitelist as whitelist
    from taiko_bot.runtime.center_startup_migration import migrate_feature_switch_db

    conn, run, source = commands
    monkeypatch.setattr(switch, '_get_db_path', _forbid)
    monkeypatch.setattr(whitelist, '_resolve_whitelist_path', _forbid)
    assert migrate_feature_switch_db(tmp_path/'unmounted.db') == {'migrated': 0, 'merged': 0}
    switch.init_db()
    assert not switch.is_feature_enabled('123', 'taiko')
    assert not switch.is_feature_enabled('qq_official:'+'A'*32, 'taiko')
    assert switch.get_feature('123', 'unknown') is None
    assert whitelist.is_group_allowed('bot', 123)
    assert not whitelist.is_group_allowed('bot', '999')
    assert not switch.is_first_handler('active')
    assert switch.is_first_handler('expired')
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(switch.is_first_handler, ['concurrent'] * 4)) == 1
        assert sum(pool.map(lambda _: switch.apply_switch('123', 'taiko', True), range(4))) == 1
    assert promote(conn, source)['resumed']
    assert switch.is_feature_enabled('onebot_v11:123', 'taiko')
    other = str(uuid4())
    activate(conn, 'control', other)
    monkeypatch.setenv('TAIKO_DA2_RUN_ID', other)
    with pytest.raises(ValueError, match='inactive'):
        whitelist.load_whitelist()
    promote(conn, source)
    assert not switch.is_feature_enabled('123', 'taiko')
    assert switch.is_first_handler('concurrent')
    with session('control', readonly=True) as cur:
        cur.execute('SELECT 1 FROM control.switch_source WHERE run_id=%s', (run,))
        assert not cur.fetchone()


def test_router_reconnect_and_duplicate_claims(commands, tmp_path):
    from da2.control_routing import RoutingStore
    store = RoutingStore(tmp_path/'old')
    assert store.rows() == [dict(id='test',role='taiko')]
    assert store.available('adapter', 'taiko', ['blocked']) == set()
    assert store.feature_flags('onebot_v11:123') == {'taiko': False}
    assert store.recent_role('scope') == 'maimai'
    assert store.recent_role('expired') is None
    store.remember_role('scope', 'taiko')
    assert store.recent_role('scope') == 'taiko'
    assert not store.claim('delivery')
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(store.claim, ['concurrent'] * 4)) == 1
    peer = RoutingStore(tmp_path/'other')
    peer.publish('maimai', [{'id':'peer','role':'maimai'}], ['excluded'])
    peer.membership('adapter', 'maimai')
    try:
        assert store.available('adapter', 'taiko') == {'taiko', 'maimai'}
        assert store.available('adapter', 'taiko', ['excluded']) == {'taiko'}
        assert store.available('unrelated', 'taiko') == {'taiko'}
        for n in range(24):
            peer.membership(f'peer-{n}', 'maimai')
        for n in range(24):
            peer.membership(f'peer-{n}', 'maimai', False)
        assert store.available('adapter', 'taiko') == {'taiko', 'maimai'}
        peer._reset()
        with ThreadPoolExecutor(max_workers=3) as pool:
            assert all(result == {'taiko'} for result in
                       pool.map(lambda _: store.available('adapter', 'taiko'), range(3)))
        peer.membership('adapter', 'maimai')
        assert store.available('adapter', 'taiko') == {'taiko', 'maimai'}
    finally:
        peer.membership('adapter', 'maimai', False)
    assert not (tmp_path/'old').exists()


@pytest.mark.usefixtures("score_contracts")
def test_pinned_router_startup_without_file_backend(commands, tmp_path):
    pytest.importorskip('sakura_command_routing')
    from da2.catalog import seed, FILES
    from da2.catalog_store import write_song_alias
    conn, run, _ = commands
    songs = json.dumps([dict(id=1, song_name='Synthetic Song', shelf_status=0,
                             level_1=1, level_2=2, level_3=3, level_4=4, level_5=0)]).encode()
    data = dict(zip(FILES, (songs, songs, b'{"songs":{},"const_table":{}}', b'[]', b'id,title,level\n'), strict=True))
    data['song_alias.json'] = b'[{"id":1,"aliases":["synth"]}]'
    seed(conn, run, data)
    with conn, conn.cursor() as cur:
        write_song_alias(cur, json.loads(data['song_alias.json']))
    child = subprocess.run([sys.executable, '-B', '-c', '''
import asyncio
import inspect
import nonebot
import sqlite3
from pathlib import Path
from types import SimpleNamespace
nonebot.init(_env_file="no-env-file")
from sakura_command_routing import runtime
from da2.control_routing import RoutingStore,install
def reject(*a,**kw):
    raise AssertionError("legacy connection attempted")
sqlite3.connect=reject
callbacks={}
def register(f):
    callbacks[f.__name__]=f
    return f
runtime.get_driver=lambda:SimpleNamespace(config=SimpleNamespace(feature_switch_data_dir="never-created"),
                                         on_startup=register,on_bot_connect=register,on_bot_disconnect=register)
original=runtime.RoutingStore
install("taiko")
assert runtime.RoutingStore is original
asyncio.run(callbacks["publish"]())
store=inspect.getclosurevars(callbacks["publish"]).nonlocals["store"]
assert isinstance(store,RoutingStore)
assert store.song_matches("synthetic",["taiko"])=={"taiko":1}
assert store.song_matches("synth",["taiko"])=={"taiko":2}
assert not Path("never-created").exists()
'''], cwd=tmp_path, timeout=40, env=dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path)))
    assert child.returncode == 0
