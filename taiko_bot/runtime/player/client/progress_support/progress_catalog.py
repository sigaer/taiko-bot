"""Region-aware progress facade shared by center and client."""
from taiko_bot.regional_progress import ProgressQueries
from taiko_bot.settings import get_settings
BASE = get_settings().root_dir
SONG_DATA_PATH = BASE / "songs" / "song_data.json"
_queries = ProgressQueries(lambda: SONG_DATA_PATH)
load_song_index = _queries.load_song_index
load_active_song_ids = _queries.load_active_song_ids
load_star_progress_chart_keys = _queries.load_star_progress_chart_keys
query_progress_items_by_star = _queries.query_progress_items_by_star
query_progress_items_by_const = _queries.query_progress_items_by_const
query_progress_items_by_pass_const = _queries.query_progress_items_by_pass_const
available_star_progress_values = _queries.available_star_progress_values
available_const_progress_keys = _queries.available_const_progress_keys
available_pass_progress_keys = _queries.available_pass_progress_keys
progress_region_label = _queries.label
