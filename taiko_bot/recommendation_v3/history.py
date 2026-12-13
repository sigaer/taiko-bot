"""Point-in-time reconstruction shared by authorized previews and historical replay."""
from collections import deque
from datetime import datetime
from pathlib import Path

from taiko_application.merged_bind import _normalize_removed_key, _song_key
from taiko_bot.runtime.player.center.history_time import local_history_time, admit_history_snapshot
from taiko_store.snapshot_history import parse_snapshot_time


def reconstruct(files, read, account, end):
    rows = None
    timed = sorted((parse_snapshot_time(Path(k), fallback_mtime=lambda: 0), k)
                   for k in files if k.startswith('history/data_'))
    for stamp, path in timed:
        if stamp <= datetime(1970, 1, 2):
            continue
        clock = local_history_time(stamp)
        if clock.timestamp() >= end:
            continue
        payload = read(path)
        meta = payload.get('_meta') or {}
        admitted = admit_history_snapshot(clock, payload, clock)
        if (meta.get('source') != 'wahlap' or str(meta.get('source_account')) != account
                or meta.get('merge_topology') or meta.get('member_ids')
                or not admitted
                or len(admitted.get('songs') or []) != len(payload.get('songs') or [])):
            rows = None
            continue
        if meta.get('full') is True:
            rows = {}
        if rows is None:
            continue
        data = payload
        updated = data.get('songs') or []
        changes = {_song_key(r): r for r in updated}
        if len(changes) != len(updated) or None in changes:
            rows = None
            continue
        rows.update(changes)
        for removed in data.get('songs_removed') or []:
            rows.pop(_normalize_removed_key(removed), None)
        if updated and rows:
            yield int(clock.timestamp()), list(rows.values()), meta.get('full') is True


def recent(view, account, current):
    if not view.manifest or not current:
        return ()
    stamp = (current.get('_meta') or {}).get('ts')
    if not stamp:
        return ()
    end = local_history_time(stamp).timestamp()
    history = deque(maxlen=5)
    for _, rows, reset in reconstruct(view.manifest['files'], view.decoded, account, end):
        if reset:
            history.clear()
        history.append(rows)
    return tuple(history)
