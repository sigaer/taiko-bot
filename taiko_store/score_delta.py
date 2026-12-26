"""Score history differences shared by the acquisition and manual writers.

Never resolve IDs on the stored rows. When a removal and a retained row
refer to the same chart after decoding, a full observation preserves both
the caller's original IDs and the state seen by history readers.
"""


def same_value(left, right):
    """JSON evidence distinguishes a count from a boolean or a decimal."""
    if left is right:
        return True
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return (left.keys() == right.keys()
                and all(same_value(value, right[key]) for key, value in left.items()))
    if isinstance(left, list):
        return len(left) == len(right) and all(map(same_value, left, right))
    return left == right


def _groups(songs):
    groups = {}
    for row in songs or ():
        groups.setdefault((row.get("song_no"), row.get("level")), []).append(row)
    return groups


def _overlap(view, removed, retained):
    """B30 and merged-account replay apply removals after replacements."""
    if not removed or not retained:
        return False
    keys = view.normalize({"songs_removed": [*removed, *retained]})["songs_removed"]

    def number(value):
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return value

    decoded = [(number(song), number(level)) for song, level in keys]
    return not set(decoded[:len(removed)]).isdisjoint(decoded[len(removed):])


def history_snapshot(view, previous, meta, current, *, groups=_groups):
    """Build a full snapshot without a baseline, otherwise a lossless delta."""
    if previous is not None:
        old, new = groups(previous.get("songs")), groups(current["songs"])
        removed = [key for key in old if key not in new]
        if not _overlap(view, removed, new):
            changed = [row for key, rows in new.items()
                       if not same_value(old.get(key), rows) for row in rows]
            result = {"_meta": {"full": False, **meta}, "songs": changed}
            for key, value in current.items():
                if key != "songs" and not same_value(previous.get(key), value):
                    result[key] = value
            if removed:
                result["songs_removed"] = [list(key) for key in removed]
            return result
    return {"_meta": {"full": True, **meta}, **current}
