"""Prevent BPM columns from becoming progress accuracy denominators."""
from bs4 import BeautifulSoup
import pytest

from taiko_bot.offline.build_nijiiro_history_simple import parse_song_table_rows
from taiko_application.dani import DaniInputs, DaniProgressService


def table(bpm=True):
    column = '<th>BPM</th>' if bpm else ''
    rows = ''.join(
        f'<tr><td>{i}曲目</td><td>{title}</td><td>おに★×9</td>'
        + (f'<td>{tempo}</td>' if bpm else '') + f'<td>{notes}</td></tr>'
        for i, title, tempo, notes in [(1, 'イイコ進化論', 270, 677), (2, 'エリンギのエクボ', 147, 687), (3, 'めたるぽりす(裏譜面)', 176, 765)]
    )
    return BeautifulSoup(f'<table><thead><tr><th></th><th>曲名</th><th>難易度</th>{column}<th>最大 コンボ数</th></tr></thead><tbody>{rows}</tbody></table>', 'html.parser').table


@pytest.mark.parametrize('bpm', [True, False])
def test_reads_combo_header_with_and_without_bpm(bpm):
    assert [s['noteCount'] for s in parse_song_table_rows(table(bpm), 'default')] == [677, 687, 765]


def test_unknown_header_is_rejected_instead_of_guessing():
    value = table()
    value.find_all('th')[-1].string = 'Unknown'
    with pytest.raises(ValueError, match='maximum combo header'):
        parse_song_table_rows(value, 'default')


def test_missing_combo_cell_is_rejected():
    value = table()
    value.tbody.tr.find_all('td')[-1].decompose()
    with pytest.raises(ValueError, match='combo'):
        parse_song_table_rows(value, 'default')


def test_correct_combo_counts_do_not_saturate_accuracy():
    service = DaniProgressService(DaniInputs({}, [], [], {}))
    songs = parse_song_table_rows(table(), 'default')
    rates = [service._accuracy_percent(dict(good=notes - 40, ok=30, bad=10, score=800000, drumroll=0), notes, 'good_over_total')
             for notes in (song['noteCount'] for song in songs)]
    assert all(96 < rate < 97 for rate in rates)
