"""Client visibility reads the canonical projection; no private catalog cache."""
from sakura_taiko_core.chart import visibility as _visibility
from taiko_bot.catalog.reader import song_index
normalize_song_id = _visibility.normalize_song_id
is_song_publicly_visible = _visibility.is_song_publicly_visible

def load_song_index():
    return song_index()

def is_song_id_publicly_visible(song_id):
    return _visibility.is_song_id_publicly_visible(song_id, song_index=load_song_index())
