"""Use the same shelf and course evidence as the Viewer computation worker."""
from pathlib import Path
from .paths import ROOT
from taiko_bot.offline import chart_availability as shared


def load_on_shelf_song_ids(song_data_path=ROOT / "songs/song_data.json"):
    return shared.load_on_shelf_song_ids(song_data_path)


def load_cn_available_chart_keys(song_data_path=ROOT / "songs/song_data.json", raw_song_data_path=None):
    return shared.load_cn_available_chart_keys(song_data_path, raw_song_data_path)
