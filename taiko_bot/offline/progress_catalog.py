"""Public on-shelf catalog still consumed by update-change rendering."""
from __future__ import annotations
from taiko_bot.offline.paths import root as _runtime_root
import json
from pathlib import Path
from functools import lru_cache
from typing import Any, Dict, Set
from sakura_taiko_core.chart import progress_catalog as domain_progress
BASE = Path(str(_runtime_root()))
SONG_DATA_PATH = BASE / "songs/song_data.json"

def load_song_index() -> Dict[int, Dict[str, Any]]:
    from taiko_bot.catalog.reader import song_index
    return song_index()

def load_active_song_ids():
    from taiko_bot.catalog.reader import capture
    return capture().song_ids()
