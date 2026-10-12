"""Bounded installed-wheel checks, including full frozen card renderer oracles.

Fixtures are source-only oracles from the locked commits, not runtime copies.
This suite deliberately does not claim full Native SQL/NoneBot validation.
"""
import ast
import base64
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import types

import pytest
from PIL import Image
from taiko_application import snapshot_history, login
from taiko_application.rendering import b30_single as shared
from taiko_store import PublicationStore

MODE = os.environ.get('EXTRACTION_TEST_MODE')
pytestmark = pytest.mark.skipif(MODE not in {'center', 'client'}, reason='requires installed-wheel sandbox runner')


def test_installed_versions_and_no_source_checkout():
    expected = '0.1.1' if MODE == 'center' else '0.1.2'
    assert importlib.metadata.version('sakura-taiko-core') == expected
    assert importlib.metadata.version('sakura-taiko-contract') == '0.1.0'
    assert 'site-packages' in shared.__file__
    assert '/install-' + MODE + '/' in shared.__file__
    for path in ['/home/sigaer/git/Sakura_bot', '/home/sigaer/taiko', '/var/tmp/taiko-application-extraction-20261012/A']:
        with pytest.raises((PermissionError, FileNotFoundError)):
            Path(path, 'taiko/bot.py' if path.endswith('/A') or path.endswith('Sakura_bot') else 'bot.py').open('rb')


@pytest.mark.parametrize('name', ['data_20250102_030405_123456_nonce.json','data_2025-01-02_03_04_05_full.json','data_bad.json'])
def test_one_history_parser_preserves_legacy_filename_and_stat_fallback(name, tmp_path):
    path = tmp_path / name
    path.write_text('{}')
    os.utime(path, (1737100000, 1737100000))
    stamp = snapshot_history.snapshot_name_time(name)
    expected = stamp or __import__('datetime').datetime.fromtimestamp(1737100000)
    assert snapshot_history.parse_snapshot_time(path) == expected
    assert snapshot_history.parse_snapshot_time(Path('missing-name.json'), fallback_mtime=lambda: 1737100000) == __import__('datetime').datetime.fromtimestamp(1737100000)
    if MODE == 'client':
        from taiko_bot.history_adapter import snapshot_name_time
        assert snapshot_name_time is snapshot_history.snapshot_name_time


def frozen_renderer(mode):
    """Load the entire old renderer, replacing only host dependency imports.

    Algorithms/render functions execute unchanged. No aggregate Bot startup or
    authority implementation is mocked and no source checkout is consulted.
    """
    source = Path(__file__).with_name('fixtures').joinpath(mode+'-b30.py.txt').read_text()
    tree = ast.parse(source)
    tree.body = [node for node in tree.body if not (isinstance(node, ast.ImportFrom) and node.level and node.module in {'score_calculator','song_visibility'})]
    module = types.ModuleType('frozen_'+mode)
    module.__file__ = str(Path(os.environ['EXTRACTION_ARTIFACT_DIR']) / 'plugins/utils/b30_single.py')
    from sakura_taiko_core.rating.v1 import build_const_table
    module.__dict__.update(PAIR_ID_GROUPS=(), build_const_table=build_const_table,
        load_rating_config=lambda path: json.loads(Path(path).read_text()),
        is_song_id_publicly_visible=lambda song_no: song_no != 999)
    exec(compile(tree, mode+'-frozen-card', 'exec'), module.__dict__)
    return module


@pytest.mark.parametrize('song_no', [7,999])
def test_actual_png_matches_full_frozen_renderer(song_no, tmp_path):
    old = frozen_renderer(MODE)
    assets = tmp_path / 'assets'
    assets.mkdir()
    template = Path(os.environ['EXTRACTION_TEMPLATE'])
    profile = shared.RenderProfile((), lambda sid: MODE == 'center' or sid != 999, MODE == 'center')
    entry = {'song_no':song_no,'level':4,'high_score':800000,'good_cnt':90,'ok_cnt':10,'bad_cnt':0,'stage_cnt':3,'option_flg':[]}
    info = {'id':song_no,'song_name':'Synthetic public card','level_4':'9','type':''}
    # Same public font environment, explicit template and identical no-rating input.
    for key in ['FONT_TITLE_PATH','FONT_SCORE_PATH','FONT_STATS_PATH','FONT_TITLE_FALLBACK_PATHS']:
        setattr(old,key,getattr(shared,key))
    kwargs = dict(template_path=template,assets_base=assets,rating_index={},const_table=[])
    expected = old.render_b30_single_card(entry,info,**kwargs)
    actual = shared.render_b30_single_card(entry,info,profile=profile,**kwargs)
    assert hashlib.sha256(actual).digest() == hashlib.sha256(expected).digest(), 'full card PNG differs from frozen renderer'
    path = Path(os.environ['EXTRACTION_ARTIFACT_DIR']) / (MODE+'-'+str(song_no)+'.png')
    path.write_bytes(actual)
    with Image.open(path) as image:
        assert image.format == 'PNG' and image.width > 0 and image.height > 0
    assert shared._compute_rating_for_entry(entry,{},[],profile=profile) == old._compute_rating_for_entry(entry,{},[])
    crown = {'_hiroba_crown':'gold'}
    assert shared._pick_crown_path(assets,crown,profile=profile) == old._pick_crown_path(assets,crown)


def test_source_publication_reader_uses_installed_code(tmp_path):
    from taiko_store.reader import read_current_json
    root = tmp_path / 'source'
    source = PublicationStore(root, 'synthetic')
    with source.exclusive():
        source.commit({'current':b'{"songs":[],"profile":{"name":"synthetic"}}'})
    value = read_current_json(root, 'synthetic')
    assert value['songs'] == []
    assert 'site-packages' in sys.modules['taiko_store.reader'].__file__


def jwt_shape():
    def part(value):return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')
    return part({'alg':'HS256','typ':'JWT'})+'.'+part({'id':1,'exp':1799999999})+'.synthetic'


def test_credential_handler_requires_explicit_host_authority_and_config(tmp_path):
    from flask import Flask
    config = tmp_path / 'config.json'
    original = '{"cookie":"old","kept":true}'
    config.write_text(original)
    with pytest.raises(TypeError):login.create_login_blueprint(config_path=config,authorize=None)
    app = Flask('synthetic-upload')
    app.register_blueprint(login.create_login_blueprint(config_path=config,authorize=lambda request: request.headers.get('X-Synthetic-Authorized')=='yes'))
    client = app.test_client()
    assert client.post('/uploadTaikoLogin',json={'token':jwt_shape()}).status_code == 403
    assert config.read_text() == original
    assert client.post('/uploadTaikoLogin',json={'token':'bad'},headers={'X-Synthetic-Authorized':'yes'}).status_code == 400
    assert client.post('/uploadTaikoLogin',json={'token':jwt_shape()},headers={'X-Synthetic-Authorized':'yes'}).status_code == 200
    assert json.loads(config.read_text()) == {'cookie':jwt_shape(),'kept':True}


def test_installed_merge_module_does_not_load_bot_aggregate(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from taiko_application import merged_bind
    from taiko_store.reader import score_read_view
    from taiko_store.merged_read import derive_merged_read
    monkeypatch.setattr(merged_bind, '_SONG_COMBO_MAP_CACHE', {(7,4):100})
    root = tmp_path / 'source'
    for identity,good in [('111',90),('222',95)]:
        payload = {'profile':{'mydon_name':identity},'achievement':{},'songs':[{'song_no':7,'level':4,'good_cnt':good,'ok_cnt':100-good,'bad_cnt':0,'high_score':800000,'stage_cnt':1}]}
        store = PublicationStore(root,identity)
        with store.exclusive():store.commit({'current':json.dumps(payload).encode()})
    with ExitStack() as stack:
        views = {identity:stack.enter_context(score_read_view(root,identity)) for identity in ['111','222']}
        result = derive_merged_read(views,['111','222'],'222','current')
    assert 'plugins.utils' not in sys.modules
    assert result['profile']['mydon_name'] == '222'


def test_nonzero_rating_and_duplicate_profile_match_frozen_core():
    old = frozen_renderer(MODE)
    groups = ((7, 8),)
    old.PAIR_ID_GROUPS = groups
    profile = shared.RenderProfile(groups, lambda sid: MODE == 'center' or sid != 999, MODE == 'center')
    index = {(sid,4):{'id':sid,'level':4,'combo':100,'score':10} for sid in [7,999]}
    table = [(10.0,10.0)]
    for song_no in [7,8,999]:
        entry = {'song_no':song_no,'level':4,'good_cnt':95,'ok_cnt':5,'dondaful_combo_cnt':0}
        expected = old._compute_rating_for_entry(entry,index,table)
        actual = shared._compute_rating_for_entry(entry,index,table,profile=profile)
        assert actual == expected
        if MODE == 'center' or song_no != 999:
            assert actual > 0
        else:
            assert actual is None

    for entry in ({"song_no":float("inf")}, {"song_no":None}):
        assert shared._compute_rating_for_entry(entry,index,table,profile=profile) == old._compute_rating_for_entry(entry,index,table)
