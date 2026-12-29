"""Incremental six-axis trend for one authorized annual replay."""
from collections import defaultdict
from itertools import groupby

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from ..b30_support import taikob_v2 as v2


def daily_results(window, snapshot):
    """Recompute only affected groups, including competing versions on removal.

    Replay orders songs by chart key. Preserve that order for tied versions and
    run the same score and deduplication kernel used by the normal V2 query.
    """
    rows = window.window_snapshots
    defaults, _ = v2.identity_inputs()
    groups = defaultdict(set)
    results = {}
    previous_keys = None

    def identity(key):
        return _get_recommend_identity_key(*key, defaults)

    for _, day in groupby(rows, key=lambda s: s.observed_at.date()):
        changed = set()
        for row in day:
            changed.update(row.changed_keys)
        if row is rows[-1] and window.end_state is not row.state:
            # Manual corrections after the window can change the final day.
            yield row.observed_at, v2.compute_all_v2_from_userdata_records(
                window.end_state.get("songs") or [], song_map=snapshot.song_map, default_ids=defaults)
            continue

        if previous_keys is not row.song_keys:
            groups.clear()
            for key in row.song_keys:
                groups[identity(key)].add(key)
            previous_keys = row.song_keys
        if not results:
            records = row.state["songs"]
        else:
            affected = {identity(key) for key in changed}
            for group in affected:
                results.pop(group, None)
            songs = row.song_map()
            records = [songs[key] for group in affected for key in sorted(groups.get(group, ()))]
        if records:
            updates = v2.compute_all_v2_from_userdata_records(
                records, song_map=snapshot.song_map, default_ids=defaults)
            for result in updates:
                results[identity((result.song_id, result.level))] = result
        yield row.observed_at, list(results.values())
