from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from da2 import catalog_donda as donda


def source():
    songs, groups = [], []
    for i, name in enumerate(donda.GROUPS, 1):
        songs.append(dict(id=i, level_4=10, level_5='-'))
        groups.append(dict(name=name, songs=[dict(songNo=str(i), title=f'Song {i}', difficulty='oni')]))
    return dict(type='dfc', level=10, data=dict(sections=groups)), songs


def test_courses_branches_and_legacy_ids():
    payload, songs = source()
    songs[0].update(level_5='10', legacy_ids=[42])
    groups = payload['data']['sections']
    for index, branch in [(1, '達人'), (2, '普通'), (2, '開幕玄人'), (2, '普通→玄人')]:
        groups[index]['songs'].append(dict(songNo='42', title=f'Song 1【{branch}】', difficulty='ura'))
    groups[-1]['songs'][0]['title'] = '旋風ノ舞【天】'
    result = donda.normalize(payload, songs, {})
    assert len(result) == 18
    assert result['SS'] == [dict(id=1, song_name='Song 1（表）')]
    assert result['地力S+'][-1] == dict(id=1, song_name='Song 1（裏）[達人]')
    assert [row['song_name'] for row in result['個人差S+'][1:]] == [
        'Song 1（裏）[普通]', 'Song 1（裏）[開幕玄人]', 'Song 1（裏）[普通→玄人]']
    assert result['地力F'][0]['song_name'] == '旋風ノ舞【天】'


@pytest.mark.parametrize('damage', [
    lambda p, g: p.update(type='fc'),
    lambda p, g: p.update(level=9),
    lambda p, g: g.pop(),
    lambda p, g: g[0].update(name='pS'),
    lambda p, g: g[0].update(name='unknown'),
    lambda p, g: g[0].update(songs=[]),
    lambda p, g: g[0]['songs'].append(g[1]['songs'][0]),
    lambda p, g: g[0]['songs'][0].update(songNo='999'),
    lambda p, g: g[0]['songs'][0].update(title=''),
    lambda p, g: g[0]['songs'][0].update(difficulty='ura'),
    lambda p, g: g[0]['songs'][0].update(difficulty='hard'),
])
def test_reject_invalid(damage):
    payload, songs = source()
    damage(payload, payload['data']['sections'])
    with pytest.raises(ValueError):
        donda.normalize(payload, songs, {})


def test_publish_only_changed_complete_supplement(monkeypatch):
    from da2.slim import catalog

    payload, songs = source()
    previous = donda.normalize(payload, songs, {})
    cur, write = Mock(), Mock()
    monkeypatch.setattr(donda.runtime, 'session', lambda domain: nullcontext(cur))
    monkeypatch.setattr(catalog, 'catalogue_rows', lambda cursor: (songs, []))
    monkeypatch.setattr(donda.catalog_store, 'read_shared_documents', lambda cur, names: {donda.NAME: previous})
    monkeypatch.setattr(donda.catalog_store, 'write_shared_documents', write)
    donda.publish(payload)
    write.assert_not_called()
    songs.append(dict(id=99, level_4=10))
    groups = payload['data']['sections']
    removed = groups[0]['songs'].pop()
    groups[0]['songs'].append(dict(songNo='99', title='New', difficulty='oni'))
    with pytest.raises(ValueError, match='lost'):
        donda.publish(payload)
    write.assert_not_called()
    groups[1]['songs'].append(removed)
    donda.publish(payload)
    write.assert_called_once_with(cur, {donda.NAME: donda.normalize(payload, songs, previous)})
