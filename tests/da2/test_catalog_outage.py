"""Regression coverage for a missing wiki response during a successful daily refresh."""
from da2.catalog_daily import SONGS, with_wiki_cache


def test_offline_uses_pg_and_does_not_mark_cache_as_live():
    prior = {SONGS: [{"arcade_availability": {"overseas": {"observed_at": "2026-01-02T03:04:00Z"}}}],
             "taiko_song_database.json": [{"songNo": 1384}]}
    supplied = {"wahlap": {"rows": []}}
    resolved = with_wiki_cache(prior, supplied)
    assert resolved["cached_wiki"] == [{"songNo": 1384}]
    assert resolved["wiki_observed_at"] == "2026-01-02T03:04:00Z"
    assert "wiki" not in resolved and "cached_wiki" not in supplied
    live = dict(supplied, wiki=[{"songNo": 1544}])
    assert with_wiki_cache(prior, live) == live
    prior[SONGS][0]["arcade_availability"]["overseas"] = {"cache_mtime": resolved["wiki_observed_at"]}
    assert with_wiki_cache(prior, supplied)["wiki_observed_at"] == resolved["wiki_observed_at"]


def test_incomplete_catalog_is_not_substituted_for_a_valid_snapshot():
    for invalid in ({}, [], [None], ["untrusted"]):
        prior = {SONGS: [], "taiko_song_database.json": invalid}
        assert "cached_wiki" not in with_wiki_cache(prior, {})


def roster(*ids, day=2):
    from types import SimpleNamespace
    from taiko_bot.offline.wahlap_catalog import fetch_catalog
    rows = [dict(id=sid, song_name=f'Song {sid}', type='new', level_4=9) for sid in ids]
    result = SimpleNamespace(raise_for_status=lambda: None,
                             json=lambda: {'data': {'total': len(rows), 'list': rows}})
    return fetch_catalog(lambda *a, **kw: result, headers={}, now=f'2026-01-0{day}T02:00:00Z')


def test_refresh_existing_rows_and_keep_manual_fields_and_independent_charts():
    from da2.catalog_daily import RAW, mainland, maintained_fields
    raw = [dict(id=1, song_name='former', type='api', level_4=8, level_5=0, shelf_status=0)]
    current = [dict(raw[0], type='local', bpm='101-150', level_5=10, legacy_ids=[901])]
    snapshot = roster(901, 2)
    rows, _ = mainland(current, snapshot)
    # A supplementary source can still describe a different release.
    songs = [dict(rows[0], song_name='former', level_4=8), rows[1]]
    renewed = maintained_fields({SONGS: current, RAW: raw}, rows, songs, snapshot)
    assert songs[0]['id'] == 1 and songs[0]['song_name'] == 'Song 901'
    assert songs[0]['level_4'] == 9 and songs[0]['level_5'] == 10
    assert songs[0]['type'] == 'local' and renewed[0]['type'] == 'new'
    assert songs[0]['bpm'] == '101-150' and songs[0]['legacy_ids'] == [901]
    assert songs[1]['id'] == 2
    assert songs[0]['arcade_availability']['cn']['levels'] == {'4': 9}


def test_truncated_success_outage_then_removal_and_return():
    import pytest
    from da2.catalog_daily import mainland
    from taiko_bot.offline.catalog_availability import retain_mainland
    songs, _ = mainland([], roster(1, 2, 3))
    with pytest.raises(ValueError, match='Incomplete Wahlap'):
        mainland(songs, roster(1))
    cached = [dict(s, shelf_status=1) for s in songs] + [{'id': 99, 'shelf_status': 1}]
    retain_mainland(cached, songs)
    cn = cached[0]['arcade_availability']['cn']
    assert cached[0]['shelf_status'] == 0 and cn['freshness'] == 'cache'
    assert cn['status'] == 'available' and cn['observed_at'] == roster(1)['observed_at']
    assert cached[-1]['arcade_availability']['cn']['status'] == 'unknown'
    removed, _ = mainland(cached, roster(2, 3, day=3))
    prior = removed[0]['arcade_availability']['cn']
    assert removed[0]['shelf_status'] == 1 and prior['status'] == 'absent'
    assert prior['last_seen_at'] == cn['observed_at'] and prior['observed_at'] != prior['last_seen_at']
    assert 'last_seen_at' not in removed[-1]['arcade_availability']['cn']
    back, _ = mainland(removed, roster(1, 2, 3, day=4))
    record = back[0]['arcade_availability']['cn']
    assert record['status'] == 'available' and record['freshness'] == 'live'
    assert record['last_seen_at'] == record['observed_at'] and back[0]['shelf_status'] == 0


def test_catalog_admits_unrated_charts_but_rejects_duplicate_and_orphan_constants():
    import pytest
    from da2.catalog_daily import validate_projection
    songs = [dict(id=1, level_4=7, level_5=9), dict(id=2, level_3=5)]
    base = 'id,difficulty\n1,oni\n'
    validate_projection(songs, songs, base)
    validate_projection(songs, songs, base + '1,edit\n2,hard\n')
    for more in ('1,oni\n', '2,edit\n', '17,hard\n'):
        with pytest.raises(ValueError, match='chart|duplicate'):
            validate_projection(songs, songs, base + more)
    with pytest.raises(ValueError, match='identity'):
        validate_projection(songs, songs[:1], base)


def test_a_number_the_catalogue_never_had_becomes_a_legacy_id_of_its_song():
    import pytest
    from da2.catalog_daily import admit_redirects, validate_projection
    base = 'id,difficulty\n1,oni\n'
    before = [dict(id=1, level_4=7), dict(id=100137, level_4=9, legacy_ids=[900])]
    after = [dict(id=1, level_4=7), dict(id=100137, level_4=9, legacy_ids=[900, 1551])]
    admit_redirects(before, {1551: 100137})
    validate_projection(before, after, base)
    # An entry or an existing legacy ID carries stored history.
    for old in (1, 900):
        with pytest.raises(ValueError, match='history migration'):
            admit_redirects(before, {1551: 100137, old: 100137})
    for changed in ([1551], []):
        moved = [dict(id=1, level_4=7, legacy_ids=[900] if changed else []),
                 dict(id=100137, level_4=9, legacy_ids=changed)]
        with pytest.raises(ValueError, match='identity'):
            validate_projection(before, moved, base)
    with pytest.raises(ValueError, match='catalog entry'):
        validate_projection(before, [dict(id=1, level_4=7, legacy_ids=[100137]), before[1]], base)



def test_first_arcade_release_is_reserved_before_wahlap_and_wiki():
    import pytest
    from da2.catalog_daily import mainland, validate_projection
    from taiko_bot.offline.ourtaiko_catalog import bind_arcade_numbers, merge_catalog
    from taiko_bot.offline.song_update_task import merge_wiki_songs
    previous = [dict(id=100137, level_4=9, ourtaiko_ids=['stable'], shelf_status=2)]
    charts = [dict(id='stable', nijiiroId=1551)]
    bound = bind_arcade_numbers(previous, charts)
    assert 'legacy_ids' not in previous[0]
    rows, national = mainland(bound, roster(1551))
    assert len(rows) == 1 and national[0]['id'] == 100137
    wiki = [dict(songNo='1551', title='Arcade')]
    merged, _ = merge_wiki_songs(rows, wiki, wiki, rows)
    songs, assigned, _ = merge_catalog(merged, charts)
    assert len(songs) == 1 and assigned == {'stable': 100137}
    assert songs[0]['legacy_ids'] == [1551] and songs[0]['nijiiro_id'] == 1551
    constants = 'id,difficulty\n100137,oni\n'
    validate_projection(previous, songs, constants)
    for number in (None, 1552):
        with pytest.raises(ValueError, match='arcade identity'):
            validate_projection(songs, [dict(songs[0], nijiiro_id=number)], constants)


def test_image_download_uses_published_wiki_and_writes_stable_song_keys(monkeypatch):
    from da2 import catalog_images as images
    from da2.catalog_daily import WIKI
    from taiko_bot.offline import song_update_task as task
    songs = [dict(id=100137, nijiiro_id=1551, wiki_song_nos=['temp']),
             dict(id=100192), dict(id=7)]
    wiki = [dict(songNo=n) for n in ('1551', 'temp', 7, '100192', '1552')]
    numeric, other = [], {}
    monkeypatch.setattr(images, 'stream', lambda songs, action: action(songs))
    monkeypatch.setattr(task, 'download_missing_fumen_images', numeric.extend)
    monkeypatch.setattr(task, 'download_other_song_fumen_images',
                        lambda rows, keys: other.update({row['songNo']: keys[row['songNo']] for row in rows}))
    images.run({SONGS: songs, WIKI: wiki}, 'wiki')
    assert numeric == [dict(songNo='100137'), dict(songNo='7')]
    assert other == {'temp': 100137}
    assert wiki[0]['songNo'] == '1551'
    monkeypatch.setattr(images, 'generate', lambda rows: other.update(rendered=len(rows)))
    images.run({SONGS: songs}, 'render')
    assert other['rendered'] == 3
