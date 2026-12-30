from copy import deepcopy
from unittest.mock import Mock

import pytest

from da2 import catalog_daily as daily, catalog_store
from da2.catalog_titles import rename_ratings, rename_shared_titles, sync_wiki_titles

OLD = '好きすぎて滅めつ！'
NEW = '好きすぎて滅！'


def song(title=OLD, **fields):
    return dict(id=1494, nijiiro_id=1494, song_name_jp=title, song_name=title,
                shelf_status=1, arcade_availability={'cn': {'status': 'absent'}}) | fields


def wiki(title):
    return [dict(songNo='1494', title=title, version=['NAC'], isDeleted=0,
                 courses={'oni': {'level': 6}, 'ura': {'level': 9}})]


def test_daily_catches_historical_correction_before_availability(monkeypatch, tmp_path):
    from taiko_bot.offline import merge_index

    monkeypatch.setattr(daily, 'BASE', tmp_path)
    monkeypatch.setattr(daily, 'constants', lambda *a: None)
    monkeypatch.setattr(merge_index, 'compute_pattern_index', lambda *a, **kw: None)
    previous = {daily.SONGS: [song()], daily.RAW: [song()], daily.WIKI: wiki(OLD),
                daily.MAPPING: {}, daily.PARAMETERS: {}, daily.V1: {'songs': {}},
                daily.V2: 'id,difficulty\n1494,oni\n', daily.INDEX: {}}
    documents = {}
    changes = daily.update_songs(previous, {'wiki': wiki(NEW)}, [], documents)
    assert list(changes) == [1494]
    for name in (daily.SONGS, daily.RAW):
        row, = documents[name]
        assert row['song_name'] == row['song_name_jp'] == NEW
        assert previous[name][0]['song_name_jp'] == OLD
        assert row['arcade_availability']['classification'] == 'overseas_only_candidate'
        assert row['arcade_availability']['overseas']['issues'] == []
    assert not sync_wiki_titles(documents[daily.SONGS], documents[daily.RAW], wiki(NEW), wiki(NEW))


def test_existing_song_keeps_its_title_key():
    rows = [song(), song(NEW, id=1495, nijiiro_id=1495)]
    assert not sync_wiki_titles(rows, deepcopy(rows), wiki(OLD), wiki(NEW))
    assert rows[0]['song_name_jp'] == OLD


def test_live_change_uses_arcade_number_and_preserves_translation():
    row = song('Earlier', id=100123, song_name='本地译名')
    changes = sync_wiki_titles([row], [deepcopy(row)], wiki('Earlier'), wiki('Corrected'))
    assert list(changes) == [100123]
    assert (row['song_name_jp'], row['song_name']) == ('Corrected', '本地译名')


@pytest.mark.parametrize('row,source,prior,fresh', [
    (song(shelf_status=0), song(), wiki(OLD), wiki(NEW)),
    (song(arcade_availability={'cn': {'status': 'absent', 'last_seen_at': 'yesterday'}}),
     song(), wiki(OLD), wiki(NEW)),
    (song('Local'), song('Local'), wiki(OLD), wiki(NEW)),
    (song(), song('Override'), wiki(OLD), wiki(NEW)),
    (song(nijiiro_id=None), song(), wiki(OLD), wiki(NEW)),
    (song(), song(), wiki(OLD), None),
    (song(), song(), wiki(OLD), wiki(NEW) * 2),
    (song(), song(), wiki(OLD), wiki('【双打】New')),
    (song(), song(), wiki(OLD), wiki('-')),
    (song('Old'), song('Old'), wiki('Old') * 2, wiki('New')),
    (song('Old'), song('Old'), wiki('New'), wiki('New')),
])
def test_unverified_or_maintained_title_is_preserved(row, source, prior, fresh):
    before = deepcopy(row)
    assert not sync_wiki_titles([row], [source], prior, fresh)
    assert row == before


def test_only_matching_labels_follow_title_with_ura_and_aliases_intact(monkeypatch):
    changes = sync_wiki_titles([song()], [song()], wiki(OLD), wiki(NEW))
    ratings = {OLD + suffix: {'id': 1494, '曲名': OLD + suffix, 'song_name_cn': OLD, 'level': level}
               for suffix, level in [('', 4), ('(裏)', 5)]}
    with pytest.raises(ValueError):
        rename_ratings({**ratings, NEW: {'id': 2}}, changes)
    rename_ratings(ratings, changes)
    assert set(ratings) == {NEW, NEW + '(裏)'}
    assert all(k == v['曲名'] and v['song_name_cn'] == NEW for k, v in ratings.items())
    aliases = [{'id': 1494, 'song_name_jp': OLD, 'aliases': ['喜欢得太过头']}]
    lines = [{'id': 1494, 'title_jp': OLD, 'title_cn': OLD}, {'id': 2, 'title_jp': OLD}]
    monkeypatch.setattr(catalog_store, 'read_shared_value',
                        lambda cur, name: deepcopy(aliases if name == 'song_alias.json' else lines))
    updated = rename_shared_titles(Mock(), changes)
    assert updated['song_alias.json'] == [dict(aliases[0], song_name_jp=NEW)]
    for name in ('taiko_goku_onis.json', 'taiko_goku_all_levels_stream.json'):
        assert updated[name] == [dict(lines[0], title_jp=NEW, title_cn=NEW), lines[1]]
