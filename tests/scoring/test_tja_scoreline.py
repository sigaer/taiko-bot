import asyncio
import json
from fractions import Fraction

import pytest

from sakura_taiko_core.score.scoreline import compute_scoreline_result, parse_scoreline_request
from taiko_bot.runtime.player import scoreline_fallback as fallback
from taiko_bot.runtime.player.tja_scoreline import predict_scoreline, _timing


def chart(body, *, course="Oni", balloons="", bpm=120):
    return f"BPM:{bpm}\nCOURSE:{course}\nLEVEL:5\nBALLOON:{balloons}\n#START\n{body}\n#END\n"


def test_microsecond_boundary_and_physical_roll_speed():
    # At 180 BPM six beats last exactly 2 s, but score as 1.999998 s.
    row = predict_scoreline(chart("1" * 831 + ",\n5000,0080,", bpm=180), 4)
    assert row['roll_total_seconds'] == 2
    assert row['goku_score'] == 831 * row['initial_points'] + 3300
    assert compute_scoreline_result(row, "goku", 30)['roll_hits'] == 60


def test_small_slot_grid_and_variable_bpm():
    off_grid = _timing(["5" + "0" * 94 + "8,"], [], "120")
    assert off_grid.rolls == [Fraction(95, 48)]
    assert off_grid.scoring_seconds == 2
    on_grid = _timing(["#MEASURE 3/4", "60", "#BPMCHANGE 60", "#DELAY 0.2", "08,"], [], "120")
    assert on_grid.rolls == [Fraction(17, 10)]
    assert on_grid.scoring_seconds == Fraction(17, 10)
    assert _timing(["5,", ",", "8,"], [], "120").scoring_seconds == 4


@pytest.mark.parametrize("level,expected", [(1, 7), (2, 8), (3, 12), (4, 17), (5, 17)])
def test_total_before_rounding_and_all_levels(level, expected):
    text = chart("1234,5800,6800,7800,", course=str(level - 1), balloons="30")
    row = predict_scoreline(text, level)
    assert row['max_combo'] == 4 and row['balloon_hits'] == 30
    assert row['goku_score'] == 4 * row['initial_points'] + 100 * (30 + expected)
    assert row['ok_points'] == row['initial_points'] // 20 * 10
    assert len(row['rating_scores']) == 7


@pytest.mark.parametrize('text', [
    chart('1,7800,', balloons='31'), chart('1,7800,'), chart('1,9800,', balloons='10'),
    chart('1,5,'), chart('1,8,'), chart('5008,'), chart('1,\n#DELAY -0.1'),
    chart('#BRANCHSTART p,1,2\n#M\n1,\n#BRANCHEND'), chart('1,', course='Easy'),
    chart('1,').replace('#START', '#START P1'), chart('1,').replace('#START', 'STYLE:Double\n#START'),
    chart('1,', bpm=0), chart('1,') + chart('2,'),
])
def test_ineligible_chart(text):
    with pytest.raises(ValueError):
        predict_scoreline(text, 4)


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback, 'CHARTS', tmp_path)
    (tmp_path / 'ese').mkdir()
    (tmp_path / 'ese/chart.tja').write_text(chart("123,"), encoding="utf-8-sig")
    path = tmp_path / 'song_data.json'
    path.write_text(json.dumps([dict(id=42, song_name_jp='Song', tja_path='chart.tja',
                                     level_4=5, max_combo=[0, 0, 0, 3])]))
    return path


def lookup(source, entry=None, command="分数线 极 id42 30"):
    request = parse_scoreline_request(command)
    return asyncio.run(fallback.with_scoreline_fallback(entry, request, 42, source))


def test_complete_record_bypasses_tja(monkeypatch):
    monkeypatch.setattr(fallback, 'song_index', lambda _: pytest.fail("unexpected catalog lookup"))
    row = dict(initial_points=1000, max_combo=1000, rating_scores={'goku': 900000})
    actual, notice = lookup(None, row)
    assert actual is row and not notice


def test_missing_and_partial_do_not_mutate_catalog(source):
    original = source.read_bytes()
    for empty in (None, {'rating_scores': {'goku': 0}}):
        row, notice = lookup(source, empty)
        assert 'TJA' in notice and '可能不准确' in notice
        assert row['rating_scores']['goku'] == 1000020
        assert row['roll_total_seconds'] == 0
        assert row['title_jp'] == 'Song'
    row, _ = lookup(source, command='分数线 金雅 id42 30')
    assert compute_scoreline_result(row, 'jinya', 30)['target_score'] == 800020
    partial = dict(id=42, rating_scores={'goku': 999900}, initial_points=0, max_combo=3)
    row, notice = lookup(source, partial)
    assert notice and row['rating_scores']['goku'] == 999900 and row['initial_points'] == 333340
    assert partial['initial_points'] == 0 and source.read_bytes() == original


@pytest.mark.parametrize('change', [
    dict(max_combo=[0, 0, 0, 5]), dict(tja_path='../ese/../../missing.tja'),
    dict(level_4='-'), dict(song_name='【双打】Song'), dict(tja_path='unknown.tja'),
])
def test_unavailable_preserves_missing_response(source, change):
    song, = json.loads(source.read_text())
    source.write_text(json.dumps([song | change]))
    assert lookup(source) == (None, '')
