import json
from pathlib import Path

import pytest

from taiko_bot.offline import song_positions as updater
from taiko_bot.song_positions import (
    GENRES, PositionIndexUnavailable, find_position, format_national_position, load_index,
)


def song(sid, title, genre='游戏音乐', order=1):
    return {'id': sid, 'song_name': title, 'song_name_jp': title, 'type': genre, 'sort': order}


def build(rows=None):
    if rows is None:
        rows = [song(1207, 'AtoZ,I leave toZ'), song(1311, '雨中的回旋曲', order=2),
                song(1310, 'Genesis Ray', order=3), song(1404, 'みんなのうた', order=4),
                song(1418, 'Sync Your World', order=5)]
    return updater.build_index(rows, updated_at='2026-10-19T12:00:00+08:00')


def test_categories_sort_independently_even_with_identical_titles():
    rows = [song(1, 'Same', order='10'), song(1, 'Same', '南梦宫原创音乐', 2),
            song(2, 'Same', order='2'), song(2, 'Same', '南梦宫原创音乐', 10)]
    payload = build(rows)
    assert build(rows[::-1]) == payload
    assert payload['categories']['游戏音乐'] == {'ordered': [2, 1], 'pending': []}
    assert payload['categories']['南梦宫原创音乐'] == {'ordered': [1, 2], 'pending': []}
    message = format_national_position(find_position(payload, 1, 'Same'))
    assert '游戏音乐：参考第 2 / 2（倒数第 1）' in message
    assert '南梦宫原创音乐：参考第 1 / 2（倒数第 2）' in message
    assert '待确认' not in message


def test_cabinet_order_for_wahlap_only_and_reordered_songs():
    namco = '南梦宫原创音乐'
    rows = [song(1503, '活声Likelihood', namco, 616), song(1502, '钝响Likelihood', namco, 617),
            song(1468, '地狱的大王', namco, 615), song(1470, 'Rough: CHA0Z', namco, 600),
            song(1500, 'LUMINΔ', order=280), song(1501, '技神暗鬼', order=279),
            song(1424, '忒啦忒啦', order=272), song(1338, 'Help me, 埼玉2000!!', '综合音乐', 1275)]
    rows.extend(song(i, str(i), '综合音乐', i) for i in range(10, 14))
    categories = build(rows)['categories']
    assert categories[namco]['ordered'] == [1470, 1468, 1503, 1502]
    assert categories['游戏音乐']['ordered'] == [1424, 1501, 1500]
    assert categories['综合音乐']['ordered'][4] == 1338


def complete_roster():
    genres = list(GENRES.values())
    return [song(i, str(i), genres[i % len(genres)], i) for i in range(1, 501)]


@pytest.mark.parametrize('order', [None, True, 1.5, -1, '', 'bad', '1'])
def test_invalid_or_conflicting_sort_retains_previous_index(tmp_path, order):
    path = tmp_path / 'index.json'
    rows = complete_roster()
    updater.refresh_positions(rows, output_path=path)
    before = path.read_bytes()
    rows.append(song(501, 'Bad', rows[0]['type'], order))
    assert updater.refresh_positions_safely(rows, output_path=path) is None
    assert path.read_bytes() == before


def test_duplicate_membership_and_missing_sort_are_rejected():
    with pytest.raises(ValueError, match='Duplicate'):
        build([song(1, 'One'), song(1, 'One', order=2)])
    with pytest.raises(ValueError, match='sort'):
        build([{'id': 1, 'type': '游戏音乐'}])


def test_supplied_cabinet_tail_and_pending_position_are_honest():
    payload = build()
    payload['categories']['游戏音乐']['pending'] = [1500, 1501]
    message = format_national_position(find_position(payload, 1207, 'AtoZ,I leave toZ'))
    assert '倒数第 5' in message and '另有 2 首位置待确认' in message
    assert '参考第 1 / 5' in message and 'sort' not in message
    assert '位置待确认' in format_national_position(find_position(payload, 1500, 'LUMINΔ'))
    assert '当前国行曲表未收录' in format_national_position(find_position(payload, 99999, 'Overseas'))


def test_publication_is_atomic_and_reader_sees_new_generation(tmp_path, monkeypatch):
    path = tmp_path / 'index.json'
    before = build()
    updater.publish_index(path, before)
    after = build([song(1418, 'Sync Your World')])
    updater.publish_index(path, after)
    assert load_index(path) == after
    assert load_index(path.with_suffix('.json.previous')) == before
    original = updater.os.replace

    def fail(source, target):
        if Path(target) == path:
            raise OSError('synthetic publication failure')
        return original(source, target)

    monkeypatch.setattr(updater.os, 'replace', fail)
    with pytest.raises(OSError, match='publication failure'):
        updater.publish_index(path, before)
    assert load_index(path) == after
    assert not list(tmp_path.glob('.*.tmp'))


@pytest.mark.parametrize('failure', ['empty', 'truncated', 'duplicate', 'wrong-version'])
def test_invalid_generation_never_overwrites_good_index(tmp_path, failure):
    path = tmp_path / 'index.json'
    payload = build()
    updater.publish_index(path, payload)
    if failure == 'empty':
        with pytest.raises(ValueError, match='incomplete'):
            updater.refresh_positions([], output_path=path)
    elif failure == 'truncated':
        with pytest.raises(ValueError, match='category incomplete'):
            updater.refresh_positions([song(i, 'One', order=i) for i in range(500)], output_path=path)
    else:
        broken = build()
        if failure == 'duplicate':
            broken['categories']['游戏音乐']['pending'].append(1207)
        else:
            broken['version'] = 2
        with pytest.raises(ValueError):
            updater.publish_index(path, broken)
    assert load_index(path) == payload


def test_safe_daily_refresh_retains_file_on_network_or_parse_failure(tmp_path, monkeypatch):
    path = tmp_path / 'index.json'
    updater.publish_index(path, build())
    before = path.read_bytes()
    monkeypatch.setattr(updater, 'refresh_positions', lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError('synthetic')))
    assert updater.refresh_positions_safely([], output_path=path) is None
    assert path.read_bytes() == before
    path.write_text('invalid')
    with pytest.raises(PositionIndexUnavailable):
        load_index(path)


def test_center_provider_and_all_position_entry_formats_use_compact_index(tmp_path, monkeypatch):
    import importlib
    import sys
    import types
    import taiko_bot
    package = types.ModuleType('position_test_public')
    package.__path__ = [str(Path(taiko_bot.__file__).parent / 'runtime/public')]
    monkeypatch.setitem(sys.modules, 'position_test_public', package)
    provider = importlib.import_module('position_test_public.provider')
    public_queries = importlib.import_module('position_test_public.public_queries')
    directory = tmp_path / 'songs'
    directory.mkdir()
    (directory / 'song_data.json').write_text(json.dumps([song(1207, 'AtoZ,I leave toZ')]))
    updater.publish_index(directory / 'cn_song_positions.json', build())
    monkeypatch.setattr(provider, 'profile', lambda: 'center')
    monkeypatch.setattr(provider, 'root', lambda: tmp_path)
    assert '倒数第 5' in public_queries.format_position_reply(provider.position(1207))
    assert provider.position(99999) is None


def test_daily_hook_uses_live_occurrences_before_deduplication(tmp_path, monkeypatch):
    from taiko_bot.offline import song_update_task as task
    live = [song(1, 'One'), song(1, 'One', '南梦宫原创音乐')]
    calls = []
    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {'data': {'list': live, 'total': len(live)}}
    config = tmp_path / 'config.json'
    config.write_text('{"cookie":"synthetic"}')
    old = tmp_path / 'old.json'
    old.write_text('[]')
    monkeypatch.setattr(task, 'CONFIG_PATH', config)
    monkeypatch.setattr(task, 'SONG_DATA_PATH', old)
    monkeypatch.setattr(task, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(task.requests, 'post', lambda *a, **kw: Response())
    monkeypatch.setattr(task, 'refresh_positions_safely', lambda rows, **kw: calls.append((rows, kw)))
    monkeypatch.setattr(task, '_load_db_bpm_map', lambda: (_ for _ in ()).throw(RuntimeError('stop-before-other-pipeline')))
    with pytest.raises(RuntimeError, match='stop-before-other-pipeline'):
        task.update_taiko_music(interactive=False)
    assert calls == [(live, {'output_path': tmp_path / 'songs/cn_song_positions.json'})]
    trigger = task.scheduler.get_job(task.SCHEDULE_JOB_TAG).trigger
    assert str(trigger.timezone) == 'Asia/Shanghai'


def test_pg_daily_positions_need_only_national_rows_and_isolate_bad_sorts(monkeypatch):
    from da2 import catalog_daily as daily
    rows = complete_roster()
    monkeypatch.setattr(daily, 'mainland', lambda current, snapshot: (current, rows))

    def stop(*args):
        raise RuntimeError('before wiki and chart updates')

    monkeypatch.setattr(daily, 'sync_wiki_titles', stop)

    def staged():
        documents = {}
        with pytest.raises(RuntimeError, match='before wiki'):
            daily.update_songs({daily.SONGS: [], daily.RAW: []}, {'wahlap': True}, [], documents)
        return documents

    assert staged()['cn_song_positions.json']['categories'] == build(rows)['categories']
    rows[0].pop('sort')
    assert staged() == {}
