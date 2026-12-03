from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
import requests

from taiko_bot.offline.catalog_availability import annotate_availability, apply_mainland_snapshot
from taiko_bot.offline.wahlap_catalog import fetch_catalog, validate_snapshot

NOW = '2026-12-03T06:30:00+00:00'


def song(sid=1, **kw):
    return {'id': sid, 'song_name_jp': f'Song {sid}', 'type': '流行音乐', **kw}


def response(rows, total=None):
    return SimpleNamespace(raise_for_status=lambda: None,
                           json=lambda: {'data': {'list': rows, 'total': len(rows) if total is None else total}})


def snapshot(rows):
    return fetch_catalog(lambda *a, **kw: response(rows), headers={'Authorization': 'test-secret'}, now=NOW)


def wiki(sid=1, deleted=0, **kw):
    return {'songNo': str(sid), 'title': f'Song {sid}', 'version': ['NAC'], 'isDeleted': deleted, **kw}


def test_full_pagination_counts_categories_and_excludes_player_fields():
    first = [song(score=999, play_cnt=12, isPlayed=True), song(type='动画音乐')]
    calls = []
    def post(url, **kw):
        calls.append(kw)
        return response(first if kw['json']['page'] == 1 else [song(2)], 3)
    result = fetch_catalog(post, headers={'Authorization': 'test-secret'}, page_size=2, now=NOW)
    assert [r['id'] for r in result['rows']] == [1, 1, 2]
    assert result['unique_ids'] == 2 and result['total'] == 3
    assert len(result['pages']) == 2
    assert all('isPlayed' not in c['json'] for c in calls)
    assert all('score' not in r and 'isPlayed' not in r and 'play_cnt' not in r for r in result['rows'])
    assert 'test-secret' not in json.dumps(result)
    assert validate_snapshot(result) is result


@pytest.mark.parametrize('rows,total', [([], 0), ([song()], 2), ([song()], None),
                                       ([song(True)], 1), ([{'id': 1}], 1)])
def test_invalid_response_cannot_be_used_to_infer_absence(rows, total):
    def post(*a, **kw):
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {'data': {'list': rows, 'total': total}})
    with pytest.raises(ValueError):
        fetch_catalog(post, headers={}, now=NOW)


def test_changing_total_repeated_pages_and_budget_are_rejected():
    for post in [lambda *a, **k: response([song()], 2 if k['json']['page'] == 1 else 3),
                 lambda *a, **k: response([song()], 2),
                 lambda *a, **k: response([song()], 100)]:
        with pytest.raises(ValueError):
            fetch_catalog(post, headers={}, page_size=1, max_pages=3, now=NOW)


def test_checksum_prevents_tampered_absence_and_membership():
    value = snapshot([song()])
    value['rows'][0]['id'] = 2
    with pytest.raises(ValueError, match='checksum'):
        apply_mainland_snapshot([song(2, shelf_status=1)], value)


def test_mainland_wins_over_deletion_and_preserves_independent_evidence():
    old = [song(shelf_status=1, nijiiro_id=1), song(2, shelf_status=0, nijiiro_id=2),
           song(3, shelf_status=1, nijiiro_id=3), song(100001, shelf_status=2)]
    frozen = deepcopy(old)
    result, report = annotate_availability(old, snapshot([song()]), [wiki(deleted=1), wiki(2), wiki(3, 1)],
                                          {'freshness': 'live', 'observed_at': NOW})
    assert old == frozen
    assert [s['shelf_status'] for s in result] == [0, 1, 1, 2]
    assert [s['arcade_availability']['classification'] for s in result] == [
        'cn_available', 'overseas_only_candidate', 'removed_candidate', 'non_arcade']
    cn = result[0]['arcade_availability']
    assert cn['overseas']['status'] == 'removed_candidate'
    assert cn['cn']['api_ids'] == [1] and cn['cn']['observed_at'] == NOW
    repeated, again = annotate_availability(result, snapshot([song()]), [wiki(deleted=1), wiki(2), wiki(3, 1)],
                                            {'freshness': 'live', 'observed_at': NOW})
    assert repeated == result and again['changes'] == []
    assert report['wahlap']['sha256'] == cn['cn']['snapshot_sha256']


def test_cached_wiki_identity_conflict_remains_unknown_and_never_blocks_cn():
    songs = [song(shelf_status=0, nijiiro_id=1), song(2, shelf_status=1, nijiiro_id=2)]
    result, _ = annotate_availability(songs, snapshot([song()]), [wiki(title='Different'), wiki(2, title='Different')],
                                      {'freshness': 'cache', 'observed_at': None, 'cache_mtime': NOW})
    assert result[0]['arcade_availability']['classification'] == 'cn_available'
    other = result[1]['arcade_availability']
    assert other['classification'] == 'pending'
    assert other['overseas']['freshness'] == 'cache' and other['overseas']['observed_at'] is None


def test_canonical_alias_and_return_then_disappearance_are_api_controlled():
    songs = [song(100001, shelf_status=2, legacy_ids=[1]), song(2, shelf_status=0)]
    result, _ = annotate_availability(songs, snapshot([song()]), [], {'freshness': 'unavailable'})
    assert result[0]['shelf_status'] == 0
    assert result[0]['arcade_availability']['cn']['api_ids'] == [1]
    result, _ = annotate_availability(result, snapshot([song(2)]), [], {'freshness': 'unavailable'})
    assert [s['shelf_status'] for s in result] == [1, 0]
    with pytest.raises(ValueError, match='IDs missing'):
        annotate_availability(songs, snapshot([song(9)]), [], {})


def test_invalid_api_aborts_updater_before_any_catalog_or_position_write(tmp_path, monkeypatch):
    from taiko_bot.offline import song_update_task as task
    catalog = tmp_path/'catalog.json'; catalog.write_text('[{"id":1,"shelf_status":0}]')
    raw = tmp_path/'raw.json'; raw.write_text('[]')
    config = tmp_path/'config.json'; config.write_text('{"cookie":"test-secret"}')
    monkeypatch.setattr(task, 'CONFIG_PATH', config)
    monkeypatch.setattr(task, 'SONG_DATA_PATH', catalog)
    monkeypatch.setattr(task, 'SONG_DATA_RAW_PATH', raw)
    monkeypatch.setattr(task.requests, 'post', lambda *a, **kw: response([song()], 5000))
    monkeypatch.setattr(task, 'refresh_positions_safely', lambda *a, **kw: pytest.fail('must not write positions'))
    before = (catalog.read_bytes(), raw.read_bytes())
    with pytest.raises(ValueError, match='Incomplete'):
        task.update_taiko_music(interactive=False)
    assert (catalog.read_bytes(), raw.read_bytes()) == before


def test_position_cli_uses_the_same_complete_snapshot_validation(tmp_path, monkeypatch):
    import sys
    from taiko_bot.offline import song_positions
    (tmp_path/'config.json').write_text('{"cookie":"synthetic-secret"}')
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs): return response([song()], 5000)
    monkeypatch.setattr(song_positions.requests, 'Session', Session)
    monkeypatch.setattr(song_positions, 'root', lambda: tmp_path)
    monkeypatch.setattr(song_positions, 'refresh_positions', lambda *a, **kw: pytest.fail('incomplete listing cannot publish'))
    monkeypatch.setattr(sys, 'argv', ['positions'])
    with pytest.raises(ValueError, match='Incomplete'):
        song_positions.main()


def test_wiki_cache_has_no_fabricated_fresh_observation(tmp_path, monkeypatch):
    from taiko_bot.offline import song_update_task as task
    path = tmp_path/'wiki.json'; path.write_text(json.dumps([wiki()]))
    monkeypatch.setattr(task, 'TAIKO_SONG_DATABASE_PATH', path)
    def fail(*a, **kw):
        raise requests.ConnectionError('synthetic outage')
    monkeypatch.setattr(task.requests, 'get', fail)
    evidence = {}
    assert task._load_optional_wiki_database(evidence=evidence) == [wiki()]
    assert evidence['freshness'] == 'cache' and evidence['observed_at'] is None
    path.unlink()
    assert task._load_optional_wiki_database(evidence=evidence) == []
    assert evidence['freshness'] == 'unavailable' and evidence['cache_mtime'] is None


def test_daily_pipeline_reapplies_api_policy_after_enrichment_and_publishes_evidence(tmp_path, monkeypatch):
    from taiko_bot.offline import song_update_task as task
    from taiko_bot.offline import ese_audio_sync, ourtaiko_catalog, catalog_chart_sync, catalog_images, catalog_publication
    songs_dir = tmp_path/'songs'; songs_dir.mkdir()
    monkeypatch.setattr(task, 'ROOT_DIR', tmp_path)
    for name in ('SONG_DATA_PATH', 'SONG_DATA_RAW_PATH', 'CONFIG_PATH', 'TAIKO_SONG_DATABASE_PATH',
                 'SONG_TJA_MAPPING_PATH', 'BRANCH_AUDIO_MANIFEST_PATH'):
        monkeypatch.setattr(task, name, songs_dir/(name+'.json'))
    task.CONFIG_PATH.write_text('{"cookie":"synthetic-secret"}')
    task.SONG_DATA_PATH.write_text(json.dumps([song(shelf_status=1, nijiiro_id=1), song(2, shelf_status=0, nijiiro_id=2)]))
    task.BRANCH_AUDIO_MANIFEST_PATH.write_text('{}')
    monkeypatch.setattr(task.requests, 'post', lambda *a, **kw: response([song(), song(type='动画音乐')]))
    monkeypatch.setattr(task.requests, 'get', lambda *a, **kw: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: [wiki(deleted=1), wiki(2)]))
    occurrences = []
    monkeypatch.setattr(task, 'refresh_positions_safely', lambda rows, **kw: occurrences.extend(rows))
    monkeypatch.setattr(task, '_load_db_bpm_map', lambda: {})
    monkeypatch.setattr(ese_audio_sync, '_ensure_ese_repo', lambda: None)
    monkeypatch.setattr(task, 'download_missing_fumen_images', lambda rows: {'downloaded_files': []})
    monkeypatch.setattr(task, 'sync_fumens_to_oss', lambda rows: None)
    def enrich(rows, **kw):
        # Simulate an upstream platform merge trying to remove an API member.
        rows[0]['shelf_status'] = 2
        rows.append(song(3, shelf_status=1, nijiiro_id=3))
        return rows
    monkeypatch.setattr(ourtaiko_catalog, 'refresh_catalog', enrich)
    monkeypatch.setattr(task, 'refresh_song_tja_mapping', lambda: {})
    monkeypatch.setattr(catalog_chart_sync, 'reconcile_charts', lambda *a, **kw: {'changed': []})
    monkeypatch.setattr(catalog_images, 'queue_chart_images', lambda *a: None)
    monkeypatch.setattr(task, '_sync_audio_and_chart_config', lambda *a: {})
    monkeypatch.setattr(task, '_audio_sync_failure_message', lambda report: None)
    monkeypatch.setattr(task, 'check_missing_audio_for_song_data', lambda rows: None)
    published = []
    monkeypatch.setattr(catalog_publication, 'sync_public_mirror', lambda path, *a: published.append(path))
    monkeypatch.setattr(task, 'sync_rating_structured_with_song_data', lambda rows: None)
    monkeypatch.setattr(task, 'sync_song_score_with_wiki', lambda rows: None)
    monkeypatch.setattr(task, 'rebuild_scoreline_dataset', lambda path: (0, 0))
    monkeypatch.setattr(catalog_images, 'backfill_images', lambda *a, **kw: {'generated': [], 'issues': []})
    monkeypatch.setattr(catalog_images, 'publish_image_archives', lambda **kw: False)
    monkeypatch.setattr(task, 'refresh_title_relations', lambda: None)
    monkeypatch.setattr(task, 'clear_song_title_showcase_caches', lambda: None)
    task.update_taiko_music(interactive=False)
    rows = json.loads(task.SONG_DATA_PATH.read_text())
    facts = {s['id']: s for s in rows}
    assert [facts[i]['shelf_status'] for i in (1, 2, 3)] == [0, 1, 1]
    assert facts[1]['arcade_availability']['classification'] == 'cn_available'
    assert facts[1]['arcade_availability']['overseas']['status'] == 'removed_candidate'
    assert facts[2]['arcade_availability']['classification'] == 'overseas_only_candidate'
    assert facts[3]['arcade_availability']['classification'] == 'pending'
    report = json.loads((tmp_path/'logs/catalog_availability_report.json').read_text())
    assert len(occurrences) == 2 and report['wahlap']['unique_ids'] == 1
    assert report['wahlap']['sha256'] == facts[1]['arcade_availability']['cn']['snapshot_sha256']
    assert report['wiki']['freshness'] == 'live'
    assert task.SONG_DATA_PATH in published
    assert 'synthetic-secret' not in json.dumps(report)
