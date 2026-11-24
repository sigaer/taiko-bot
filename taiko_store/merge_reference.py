"""Public combo metadata from one revision of Catalog Authority."""
import json
from pathlib import Path
import os
from typing import Dict, Optional
from taiko_application.merged_bind import SongKey, _safe_int

SONG_DATA_PATH = Path(os.getenv("TAIKO_CENTER_ROOT", "/home/sigaer/taiko")) / "songs" / "song_data.json"
from functools import lru_cache

def _load_song_combo_map() -> Dict[SongKey, int]:
    from taiko_bot.catalog.reader import capture
    try: view = capture()
    except ValueError: return {}
    return _combo_map(view.revision, view.policy_version)

@lru_cache(maxsize=3)
def _combo_map(revision, policy_version):
    combo_map: Dict[SongKey, int] = {}
    try:
        from taiko_bot.catalog.reader import project_song_rows
        rows = project_song_rows()
    except Exception:
        rows = []
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            song_no = _safe_int(row.get("id"), -1)
            if song_no <= 0:
                continue
            max_combo = row.get("max_combo")
            if isinstance(max_combo, list):
                for idx, raw_combo in enumerate(max_combo, start=1):
                    combo = _safe_int(raw_combo, 0)
                    if combo > 0:
                        combo_map[(song_no, idx)] = combo
            elif max_combo not in (None, "", "-"):
                combo = _safe_int(max_combo, 0)
                if combo > 0:
                    combo_map[(song_no, 4)] = combo

    return combo_map
