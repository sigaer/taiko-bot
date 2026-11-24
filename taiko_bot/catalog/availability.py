"""Compatibility call names, single read-only Authority port for every host."""
from pathlib import Path
import os
from .reader import capture

def view_for_path(song_data_path=None):
    root=os.environ.get('TAIKO_CATALOG_ROOT')
    if not root and song_data_path is not None: root=Path(song_data_path).parent.parent/'catalog'
    return capture(root)

def load_on_shelf_song_ids(song_data_path=None):
    return view_for_path(song_data_path).song_ids()

def load_cn_available_chart_keys(song_data_path=None, raw_song_data_path=None):
    return {(s,d) for s,d in view_for_path(song_data_path).chart_keys() if d in (4,5)}

def load_recommendation_chart_keys(song_data_path=None, *, profile='ordinary'):
    return view_for_path(song_data_path).chart_keys('recommendation_eligible',profile=profile)

def catalog_report(song_data_path=None):
    return view_for_path(song_data_path).report()

def is_current_song_id(song_id):
    try:return int(song_id) in capture().song_ids()
    except (TypeError,ValueError):return False
