"""Hand-calculated chart-relative event fixtures; no audio alignment claim."""
import pytest

from sakura_taiko_core.parser.chart_analysis import parse_tja_multi, estimate_section_note_count
from sakura_taiko_core.parser.tja import parse_tja_roll_metadata


def tja(body, headers=""):
    return f"TITLE:Golden\nBPM:120\n{headers}\nCOURSE:Oni\nLEVEL:1\n#START\n{body}\n#END"


@pytest.mark.parametrize("body", ["10001000, // bar one", "1000 // first half\n1000, // second half"])
def test_inline_comment_preserves_structure(body):
    _, sections = parse_tja_multi(tja(body))
    assert len(sections) == 1
    assert estimate_section_note_count(sections[0]) == 2
    assert sections[0].bars[0].raw_digits == "10001000"


@pytest.mark.parametrize("body,end", [
    ("50\n#BPMCHANGE 240\n008000,", .75),
    ("50\n#DELAY 1\n008000,", 2),
    ("50\n#DELAY .25\n008000,", 1.25),
    ("50\n#DELAY +.25\n008000,", 1.25),
    ("50\n#DELAY 0.25\n008000,", 1.25),
    ("50\n#DELAY -.25\n008000,", .75),
    ("50\n#DELAY 1e999\n008000,", 1),
    ("#MEASURE 3/4\n50008000,", .75),
])
def test_core_event_timeline(body, end):
    result = parse_tja_roll_metadata(tja(body))["oni"]
    assert result["rolls"] == [{"type": "5", "start": 0, "end": end, "duration": end}]


@pytest.mark.parametrize("offset", [-1, 0, 1.5])
def test_core_events_are_chart_relative(offset):
    result = parse_tja_roll_metadata(tja("50008000,", f"OFFSET:{offset}"))["oni"]
    assert result["rolls"][0]["start"] == 0
    assert result["rolls"][0]["end"] == 1


@pytest.mark.parametrize("bpm", ["0", "-1", "1e999"])
def test_invalid_initial_bpm_uses_positive_default(bpm):
    result = parse_tja_roll_metadata(tja("5008,").replace("BPM:120", f"BPM:{bpm}"))["oni"]
    assert result["roll_times"] == [1.5]


@pytest.mark.parametrize("empty_bar", [False, True])
def test_invalid_bpmchange_preserves_last_valid_tempo(empty_bar):
    body = "5008,\n#BPMCHANGE -1\n" + (",\n" if empty_bar else "") + "5008,"
    result = parse_tja_roll_metadata(tja(body))["oni"]
    assert result["roll_times"] == [1.5, 1.5]
    assert result["rolls"][1]["start"] == (4 if empty_bar else 2)


def test_structural_metadata_retains_url():
    meta, sections = parse_tja_multi(tja("10001000, // notes", "WAVE:https://example.test/song.ogg"))
    assert meta["wave"] == "https://example.test/song.ogg"
    assert estimate_section_note_count(sections[0]) == 2


@pytest.mark.parametrize("marker", ["7", "9"])
def test_balloon_cross_bar_missing_metadata_and_following_roll(marker):
    result = parse_tja_roll_metadata(tja(f"00{marker}0,\n#DELAY .25\n0081,\n5008,"))["oni"]
    balloon = result["balloon_events"][0]
    assert balloon["start"] == 1
    assert balloon["end"] == 3.25
    assert balloon["duration"] == 2.25
    assert balloon["required_hits"] is None
    assert result["rolls"] == [{"type": "5", "start": 4.25, "end": 5.75, "duration": 1.5}]
