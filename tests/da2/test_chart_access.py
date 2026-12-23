import stat

import pytest
from PIL import Image

from maintenance.da2.production import chart_access

SONG = {'id': 1501, 'tja_path': 'song.tja', 'level_4': 9, 'level_5': '-'}


@pytest.fixture
def chart(tmp_path):
    path = tmp_path / 'Oni/1501.png'
    path.parent.mkdir()
    Image.new('RGB', (8, 8)).save(path)
    path.chmod(0o670)
    return path


def test_permissions_fixed_in_place_without_touching_unpublished_files(tmp_path, chart):
    songs = [SONG, dict(SONG, id=2, tja_path=None), dict(SONG, id=3, song_name='【双打】test')]
    assert list(chart_access.expected_images(tmp_path, songs)) == [chart]
    inode, before = chart.stat().st_ino, chart.read_bytes()
    assert chart_access.audit(tmp_path, songs, repair=True)
    assert stat.S_IMODE(chart.stat().st_mode) == 0o644
    assert chart.stat().st_ino == inode and chart.read_bytes() == before
    assert not chart_access.check_image(chart, repair=True)
    assert chart_access.audit(tmp_path, songs, repair=False)


def test_new_difficulty_must_exist_after_backfill(tmp_path, chart, capsys):
    songs = [dict(SONG, level_5=10)]
    assert chart_access.audit(tmp_path, songs, repair=True)
    assert not chart_access.audit(tmp_path, songs, repair=False)
    assert 'InnerOni/1501.png' in capsys.readouterr().err
    inner = tmp_path / 'InnerOni/1501.png'
    inner.parent.mkdir()
    inner.write_bytes(chart.read_bytes())
    assert chart_access.audit(tmp_path, songs, repair=False)


def test_viewer_needs_read_access_even_if_file_exists(tmp_path, chart, monkeypatch):
    def denied(*args):
        raise PermissionError('access denied')

    monkeypatch.setattr(chart_access.os, 'open', denied)
    assert not chart_access.audit(tmp_path, [SONG], repair=False)


@pytest.mark.parametrize('link', ['hard', 'symbolic', 'directory'])
def test_repair_refuses_linked_files(tmp_path, chart, link):
    if link == 'directory':
        target = chart.parent.rename(tmp_path / 'private')
        chart.parent.symlink_to(target)
        original = target / chart.name
    else:
        original = chart.rename(tmp_path / 'private.png')
        if link == 'hard':
            chart.hardlink_to(original)
        else:
            chart.symlink_to(original)
    assert not chart_access.audit(tmp_path, [SONG], repair=True)
    assert stat.S_IMODE(original.stat().st_mode) == 0o670


def test_error_page_cannot_be_published_as_a_chart(tmp_path, chart):
    chart.write_bytes(b'<!doctype html>error')
    assert not chart_access.audit(tmp_path, [SONG], repair=True)
    assert stat.S_IMODE(chart.stat().st_mode) == 0o670
    assert not chart_access.audit(tmp_path, [SONG], repair=False)


def test_viewer_rejects_truncated_png(tmp_path, chart):
    chart.write_bytes(chart.read_bytes()[:-20])
    assert not chart_access.audit(tmp_path, [SONG], repair=False)
