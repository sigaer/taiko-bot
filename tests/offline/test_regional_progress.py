import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib
import json
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from taiko_bot.regional_progress import (ProgressQueries, ProgressCatalogUnavailable,
    project_catalog, progress_scope, region_for_source)
from taiko_bot.offline.catalog_availability import annotate_availability, apply_mainland_snapshot
from taiko_bot.offline.wahlap_catalog import fetch_catalog


def sample_catalog():
    songs = [dict(id=i, song_name_jp=f'Song {i}', song_name=f'Song {i}',
                  nijiiro_id=i, shelf_status=0 if i in (1, 3, 231) else 1,
                  level_4=9, level_5=9, sort=i) for i in (1, 2, 3, 4, 5, 231)]
    rows = [dict(id=i, song_name_jp=f'Song {i}', level_4=4, level_5=0) for i in (1, 3, 231)]
    snapshot = fetch_catalog(lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None,
        json=lambda: {'data': {'list': rows, 'total': len(rows)}}), headers={})
    wiki = [dict(songNo=str(i), title=f'Song {i}', version=['NAC'], isDeleted=int(i in (1, 4, 231)),
                 courses={'oni': {'level': 4}, 'ura': {'level': 4} if i == 3 else None})
            for i in (1, 2, 3, 4, 231)]
    result, _ = annotate_availability(songs, snapshot, wiki, {'freshness': 'live'})
    return result, [{**r, 'shelf_status': 0} for r in rows]


@pytest.fixture
def catalog_path(tmp_path):
    songs, raw = sample_catalog()
    p = tmp_path / 'song_data.json'
    p.write_text(json.dumps(songs))
    (tmp_path / 'song_data_raw.json').write_text(json.dumps(raw))
    (tmp_path / 'song_difficulty.json').write_text(json.dumps({'4.0': [1, 2, 3, 100003, 4, 5]}))
    (tmp_path / 'rating_structured_with_ids.json').write_text(json.dumps({'songs': [
        dict(id=i, level=level, score=4.0) for i, level in ((1, 4), (2, 4), (3, 4), (3, 5), (4, 4), (5, 4))]}))
    (tmp_path / 'music_donda_list.json').write_text(json.dumps({'SS': [
        dict(id=i, song_name=f'Song {i}' + ('（裏）' if level == 5 else ''))
        for i, level in ((1, 4), (2, 4), (3, 4), (3, 5), (4, 4), (5, 4))]}))
    return p


def test_authoritative_courses_independent_regions_and_no_mutation():
    songs, raw = sample_catalog()
    before = deepcopy(songs)
    cn = project_catalog(songs, raw, 'cn')
    overseas = project_catalog(songs, raw, 'overseas')
    assert cn.charts == {(1, 4), (3, 4), (231, 4)}
    assert overseas.charts == {(2, 4), (3, 4), (3, 5)}
    assert cn.songs[3]['level_4'] == 4 and cn.songs[3]['level_5'] == '-'
    assert overseas.songs[2]['shelf_status'] == 0
    assert songs == before and songs[2]['level_4'] == 9


def test_missing_evidence_and_invalid_difficulties_fail_closed():
    songs, raw = sample_catalog()
    for song in songs:
        song.pop('arcade_availability')
    with pytest.raises(ProgressCatalogUnavailable):
        project_catalog(songs, raw, 'overseas')
    raw[0].update(level_4=0, level_5=True)
    assert project_catalog(songs, raw, 'cn').charts == {(3, 4), (231, 4)}
    assert region_for_source('manual') == 'cn'
    with pytest.raises(ProgressCatalogUnavailable):
        region_for_source(None)


@pytest.mark.parametrize('source,expected', [('wahlap', {(1, 4), (3, 4), (231, 4)}),
                                          ('hiroba', {(2, 4), (3, 4), (3, 5)})])
@pytest.mark.parametrize('host', ['center', 'client'])
def test_real_host_queries_share_region_and_filter_each_course(catalog_path, monkeypatch, source, expected, host):
    from taiko_bot import settings
    monkeypatch.setattr(settings, 'get_settings', lambda: SimpleNamespace(root_dir=catalog_path.parent.parent))
    facade = importlib.import_module(f'taiko_bot.runtime.player.{host}.progress_support.progress_catalog')
    monkeypatch.setattr(facade, 'SONG_DATA_PATH', catalog_path)
    with progress_scope(catalog_path, source):
        assert facade.load_star_progress_chart_keys() == expected
        assert {(r.song_id, r.level) for r in facade.query_progress_items_by_star(4)} == expected
        assert facade.available_star_progress_values() == {4}
        for query in (facade.query_progress_items_by_const, facade.query_progress_items_by_pass_const):
            assert {(r.song_id, r.level) for r in query(4.0 if query == facade.query_progress_items_by_const else '4.0')} == expected - {(231, 4)}
        assert facade.available_const_progress_keys() == {'4.0'}
        assert facade.available_pass_progress_keys() == {'4.0'}


def test_client_core_012_accepts_the_same_regional_projection(catalog_path, monkeypatch):
    import importlib.util
    import sys
    import sakura_taiko_core.chart
    path = Path(__file__).resolve().parents[2] / 'packages/sakura-taiko-core/core/chart/progress_catalog.py'
    spec = importlib.util.spec_from_file_location('qa_client_progress_catalog', path)
    domain = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, domain)
    spec.loader.exec_module(domain)
    monkeypatch.setattr(sakura_taiko_core.chart, 'progress_catalog', domain)
    monkeypatch.setitem(sys.modules, 'sakura_taiko_core.chart.progress_catalog', domain)
    queries = ProgressQueries(lambda: catalog_path)
    with progress_scope(catalog_path, 'hiroba'):
        assert {(r.song_id, r.level) for r in queries.query_progress_items_by_star(4)} == {(2, 4), (3, 4), (3, 5)}
        assert queries.available_star_progress_values() == {4}


def test_cached_overseas_proof_keeps_course_checks_and_excludes_double_play():
    songs, raw = sample_catalog()
    for song in songs:
        song['arcade_availability']['overseas']['freshness'] = 'cache'
    songs[1]['song_name_jp'] = '【双打】Song 2'
    songs[2]['arcade_availability']['overseas']['levels']['5'] = 0
    assert project_catalog(songs, raw, 'overseas').charts == {(3, 4)}


def test_intermediate_update_refreshes_cn_proof_before_optional_enrichment():
    songs, raw = sample_catalog()
    before_overseas = deepcopy(songs[1]['arcade_availability']['overseas'])
    rows = [dict(id=2, song_name_jp='Song 2', level_4=3, level_5=0)]
    snapshot = fetch_catalog(lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None,
        json=lambda: {'data': {'list': rows, 'total': 1}}), headers={})
    apply_mainland_snapshot(songs, snapshot, annotate=False)
    assert project_catalog(songs, raw, 'cn').charts == {(2, 4)}
    assert songs[1]['arcade_availability']['cn']['levels'] == {'4': 3}
    assert songs[1]['arcade_availability']['overseas'] == before_overseas


def test_request_scope_isolated_for_concurrent_accounts_and_catalog_refresh(catalog_path):
    queries = ProgressQueries(lambda: catalog_path)
    barrier = Barrier(2)
    def work(source):
        with progress_scope(catalog_path, source):
            barrier.wait(timeout=5)
            return queries.load_star_progress_chart_keys()
    with ThreadPoolExecutor(2) as pool:
        cn, overseas = pool.map(work, ('wahlap', 'hiroba'))
    assert cn != overseas and (1, 4) in cn and (1, 4) not in overseas
    with pytest.raises(RuntimeError):
        with progress_scope(catalog_path, 'hiroba'):
            raise RuntimeError('cancelled render')
    assert queries.load_star_progress_chart_keys() == cn
    songs = json.loads(catalog_path.read_text())
    songs[0]['arcade_availability']['cn']['status'] = 'absent'
    catalog_path.write_text(json.dumps(songs))
    with progress_scope(catalog_path, 'wahlap'):
        assert (1, 4) not in queries.load_star_progress_chart_keys()


@pytest.mark.parametrize('host', ['center', 'client'])
def test_real_renderers_custom_lists_scores_rows_and_summary_share_scope(catalog_path, monkeypatch, host):
    from taiko_bot import settings
    monkeypatch.setattr(settings, 'get_settings', lambda: SimpleNamespace(root_dir=catalog_path.parent.parent))
    facade = importlib.import_module(f'taiko_bot.runtime.player.{host}.progress_support.progress_catalog')
    monkeypatch.setattr(facade, 'SONG_DATA_PATH', catalog_path)
    render = importlib.import_module(f'taiko_bot.runtime.player.{host}.progress_support.render')
    monkeypatch.setattr(render, 'BASE', catalog_path.parent.parent)
    # The renderer's named-list path is BASE/songs; fixtures live in tmp_path.
    (catalog_path.parent.parent / 'songs').mkdir(exist_ok=True)
    named = catalog_path.parent.parent / 'songs/music_donda_list.json'
    named.write_text((catalog_path.parent / 'music_donda_list.json').read_text())
    captured = []
    monkeypatch.setattr(render, '_render_progress_table_image', lambda **kw: captured.append(kw) or b'image')
    scores = [dict(song_no=i, level=l, high_score=100, clear_cnt=1)
              for i, l in ((1, 4), (2, 4), (3, 4), (3, 5), (4, 4))]
    with progress_scope(catalog_path, 'hiroba'):
        best = render._build_best_entry_map(scores)
        assert set(best) == {(2, 4), (3, 4), (3, 5)}
        render.render_progress_image_bytes_by_list('synthetic', 'SS', userdata={'songs': scores})
        assert {(r['song_id'], r['level']) for r in captured[-1]['rows']} == set(best)
        summary = render.build_star_progress_summary([(i, l, 'S') for i, l in best], best)
        assert summary.total_count == summary.played_count == 3


def test_native_binding_source_is_captured_before_materialization(tmp_path, monkeypatch):
    from taiko_bot.runtime.player.center import tinfo_provider
    provider = tinfo_provider.TinfoHostProvider(connection_factory=lambda: pytest.fail('SQL'), userdata_root=tmp_path)
    entry = {'current_slot': 0, 'current_index': 1, 'ids': ['111', '222'],
             'sources': {'111': 'wahlap', '222': 'hiroba'}}
    monkeypatch.setattr(provider, '_snapshot', lambda *a: ([], entry, 'observation'))
    class Stop(Exception): pass
    def stop(*a, **k): raise Stop()
    monkeypatch.setattr(tinfo_provider, 'materialize_merged_bind_userdata', stop)
    with pytest.raises(Stop):
        provider.prepare('actor', 'principal')
    assert provider.progress_source == 'hiroba'


def test_remote_provider_uses_explicit_binding_source_for_selected_profile(monkeypatch):
    from taiko_bot.runtime.player.client import provider as remote
    from taiko_bot.viewer_client import CenterBindSlot
    slots = [CenterBindSlot(1, '111', 1, False, 'wahlap'),
             CenterBindSlot(2, '222', 1, True, 'hiroba')]
    monkeypatch.setattr(remote, 'fetch_center_bind_info', lambda *a:
        dict(id='merged', visible=1, currentSlot=0, currentSource='wahlap', bindings=slots))
    provider = remote.TinfoHostProvider(settings=SimpleNamespace())
    monkeypatch.setattr(remote, '_read', lambda *a, **k: ({'songs': []}, {'revision': 1}))
    private = provider.prepare('onebot_v11:123', 'onebot_v11:123')
    assert private.authorized_target.profile_source == '222'
    assert provider.progress_source == 'hiroba'


@pytest.mark.parametrize('host', ['center', 'client'])
@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('revoked', [False, True])
def test_actual_handler_uses_captured_account_and_rechecks_before_delivery(catalog_path, monkeypatch, host, source, revoked):
    import re
    from taiko_application.commands import CommandContext, CommandResult
    from taiko_application.commands.progress import execute_progress, ProgressPorts
    from taiko_bot.runtime.player.authority import TinfoDenied, TinfoUnavailable, AuthorizedDelivery
    from taiko_bot.runtime.player.render_executor import RenderExecutor, RenderBusy
    from taiko_bot.runtime.player.render_resources import request_resources
    from taiko_bot import public_data
    monkeypatch.setattr(public_data, 'ensure_asset_resource_available', lambda *a: (True, ''))
    facade = importlib.import_module(f'taiko_bot.runtime.player.{host}.progress_support.progress_catalog')
    monkeypatch.setattr(facade, 'SONG_DATA_PATH', catalog_path)

    async def scenario():
        inputs, renders = RenderExecutor(1), RenderExecutor(1)
        delivered, replies, captured = [], [], []
        state = {'allowed': True}
        private = SimpleNamespace(current={'songs': []}, history=(), current_failure=None,
                                  authorized_target=SimpleNamespace(user_id='222'))
        class Provider:
            progress_source = source
            def prepare(self, *a, **kw): return private
            def verify(self, value):
                if not state['allowed']: raise TinfoDenied()
        provider = Provider()
        async def deliver(delivery, event, result):
            delivery._verify()
            delivered.append(result)
        async def reply(*args): replies.append(args[-1])
        def render_star(**kw):
            captured.append({(r.song_id, r.level) for r in facade.query_progress_items_by_star(kw['star_value'])})
            state['allowed'] = not revoked
            return b'png'
        render = SimpleNamespace(BASE=catalog_path.parent, render_star_progress_image_bytes=render_star)
        for name in ('render_pass_progress_image_bytes', 'render_progress_image_bytes', 'render_progress_image_bytes_by_list'):
            setattr(render, name, lambda **kw: pytest.fail('wrong command'))
        dani = SimpleNamespace(parse_dani_progress_request=lambda t:None, DOJO_DATA_VERSION='2026',
            CURRENT_DANI_VERSION='2025', DOJO_VERSIONS={'2026'}, render_dani_progress_image_bytes=lambda **kw:None)
        helpers = SimpleNamespace(_normalize_identity_key=lambda x:x, get_identity_key=lambda **kw:'actor',
            _resolve_requested_identity_key=lambda e:('actor', True), _finish_text_reply=reply)
        entry = SimpleNamespace(helpers=helpers, create_provider=lambda:provider, TinfoDenied=TinfoDenied,
            TinfoUnavailable=TinfoUnavailable, MergedBindError=ValueError, AuthorizedDelivery=AuthorizedDelivery, deliver=deliver)
        path = Path(__file__).resolve().parents[2] / 'taiko_bot/runtime/player/progress.py'
        nodes = [n for n in ast.parse(path.read_text()).body if getattr(n, 'name', '') in ('build_ports', 'progress_handle')]
        for n in nodes: n.decorator_list = []
        ns = dict(prepare_progress=lambda *a:('4星进度', 1), CommandContext=CommandContext, CommandResult=CommandResult,
            extract_match=lambda e:None, entry=entry, modules=lambda:(render,dani,facade), PROFILE=host,
            input_executor=inputs, executor=renders, RenderBusy=RenderBusy, thaw=lambda x:x,
            execute_progress=execute_progress, ProgressPorts=ProgressPorts, partial=__import__('functools').partial,
            STAR_PROGRESS_REGEX=re.compile(r'(?P<star>[1-9])星进度'), STAR_PROGRESS_VALUE_MAP={},
            request_resources=request_resources, progress_scope=progress_scope, ProgressCatalogUnavailable=ProgressCatalogUnavailable)
        tree = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), *nodes], type_ignores=[])
        exec(compile(ast.fix_missing_locations(tree), str(path), 'exec'), ns)
        try:
            await ns['progress_handle'](object(), object())
            assert captured == [{(1, 4), (3, 4), (231, 4)} if source == 'wahlap' else {(2, 4), (3, 4), (3, 5)}]
            assert bool(delivered) != revoked
            assert bool(replies) == revoked
            if delivered:
                assert ('国行' if source == 'wahlap' else '海外街机') in delivered[0].prefix_text
        finally:
            await inputs.shutdown()
            await renders.shutdown()
    asyncio.run(scenario())
