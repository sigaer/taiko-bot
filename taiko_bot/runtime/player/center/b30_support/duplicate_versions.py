"""Use one catalog revision across scoring, BXX and recommendations."""
from ..duplicate_versions import _group_cache, build_duplicate_song_groups, duplicate_identity_key
from taiko_bot.runtime.public.config import root

SONG_DATA_PATH = root() / "songs/song_data.json"
