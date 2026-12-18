"""Compare ordered snapshot events with the frozen client trend reader in memory."""

from collections import Counter
from pathlib import Path
from itertools import zip_longest
import os
import time

import orjson

from taiko_bot.history_adapter import iter_trend_history
from taiko_store.snapshot_history import parse_snapshot_time
from .snapshot import Snapshot, deleted, sources


def is_full(doc):
    meta = doc.get("_meta") or {}
    return bool(meta.get("full")) or (not meta and {"profile", "achievement", "songs"} <= doc.keys())


def history_order(key, ns):
    return parse_snapshot_time(Path(key), fallback_mtime=lambda: ns / 1e9), key


def apply(events, stats):
    songs = None
    for stamp, doc in events:
        if is_full(doc):
            songs = {}
            profile, achievement = doc.get("profile", {}), doc.get("achievement", {})
        elif songs is None:
            stats["before_baseline"] += 1
            continue
        else:
            profile = doc.get("profile", profile) or {}
            achievement = doc.get("achievement", achievement) or {}
        for song in doc.get("songs") or []:
            songs[song.get("song_no"), song.get("level")] = song
        if not is_full(doc):
            for pair in doc.get("songs_removed") or []:
                songs.pop(tuple(pair), None)
        yield stamp, dict(profile=profile, achievement=achievement, songs=list(songs.values()))


def compare(snap, cid, decoded, stats):
    items, events = [], []
    for key, material in snap.view(cid).items():
        if not key.startswith("history/"):
            continue
        ns = snap.times(cid, key)[0]
        doc = decoded[material.digest]
        items.append(dict(historyFormat="raw-v1", fileName=key[8:], fileMtime=ns / 1e9, payload=doc))
        events.append((*history_order(key, ns), doc))
    events.sort(key=lambda row: row[:2])
    for a, b in zip_longest(iter_trend_history(items), apply(((t, d) for t, _, d in events), stats)):
        stats["steps"] += 1
        if a != b:
            stats["step_mismatch"] += 1
    stats["history_entries"] += len(items)


def inspect(snap):
    stats = Counter(sources=1, commits=len(snap.commits), deletion_edges=len(snap.tombstones))
    for reason, _, detail in snap.gaps:
        stats[reason] += 1
        if reason == "orphan_object":
            stats["orphan_bytes"] += int(detail)
    decoded = {}
    for key, f in snap.files.items():
        if key.startswith("objects/"):
            stats["objects"] += 1
        if key.startswith("objects/") or key in snap.projection:
            if f.digest not in decoded:
                decoded[f.digest] = orjson.loads(f.raw)
    active = snap.view(snap.head)
    stats["current"] = int("current" in active)
    stats["heads"] = int(bool(snap.head))
    for key, f in active.items():
        if key != "current":
            stats["history"] += 1
            if not snap.head:
                stats["legacy_history" if "current" in active else "history_only"] += 1
            if not isinstance(decoded[f.digest].get("songs"), list):
                stats["nonstandard_history"] += 1
    compare(snap, snap.head, decoded, stats)
    older = Counter()
    for cid in snap.commits:
        if cid != snap.head:
            compare(snap, cid, decoded, older)
    stats.update({"older_" + k: v for k, v in older.items()})
    return stats


def audit(root, shapes=None):
    if os.environ.get("TZ") != "Asia/Shanghai":
        raise ValueError("set TZ=Asia/Shanghai")
    time.tzset()
    total = Counter()
    start = sources(root)
    for sid in start:
        try:
            snap = Snapshot(root, sid)
            total.update(inspect(snap))
            if shapes is not None:
                # Counts only, no source identifiers, keys, scores, timestamps or digests.
                views = sorted(snap.commits, key=lambda c: snap.commits[c]["sequence"]) or [None]
                sizes = [
                    [len(snap.view(cid)) - int("current" in snap.view(cid)), int("current" in snap.view(cid))]
                    for cid in views
                ]
                shapes.append(
                    [int(bool(snap.head)), int(any(g[0] == "missing_parent" for g in snap.gaps)), sizes]
                )
        except Exception as error:
            total["blocked_" + type(error).__name__] += 1
    total["source_set_changed"] = int(start != sources(root))
    for _, files in deleted(root):
        total["deleted_bundles"] += 1
        total["deleted_files"] += len(files)
        total["deleted_bytes"] += sum(len(f.raw) for f in files.values())
    return total


if __name__ == "__main__":
    import sys

    shapes = []
    counts = audit(Path(sys.argv[1]), shapes)
    if len(sys.argv) > 2:
        with open(sys.argv[2], "xb") as f:
            f.write(orjson.dumps(sorted(shapes)))
    print(orjson.dumps(counts, option=orjson.OPT_SORT_KEYS).decode())
    if any(
        v and ("mismatch" in k or k.startswith("blocked") or k.endswith("changed")) for k, v in counts.items()
    ):
        sys.exit(1)
