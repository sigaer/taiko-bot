"""Recall before display truncation, using existing Bot generators unchanged."""
from copy import deepcopy


def build_pools(current, modes, *, calculator, targets):
    records = current.get('songs', [])
    scores = {}
    for record in records:
        try:
            key = int(record['song_no']), int(record['level'])
            score = int(record['high_score'])
        except (KeyError, TypeError, ValueError):
            continue
        scores[key] = max(scores.get(key, 0), score)
    stats, songs_cfg, table = calculator.build_all_stats_from_records(
        records, json_path=targets.RATING_PATH)
    # The generator already visits this metadata on every normal request. This
    # removes only its display quota, not its availability/identity/skill gates.
    maximum = max(1, len(songs_cfg))
    pools = {}
    for mode in modes:
        if mode.startswith('six:'):
            rows = deepcopy(calculator.recommend_songs(
                stats, songs_cfg, table, best_key=mode[4:], limit=maximum))
            for row in rows:
                row['score'] = scores.get((row['song_id'], row['level']))
        elif mode in ('full_combo', 'dondaful'):
            # Score quantiles cannot assess crowns. Preserve this dedicated
            # command's ordinary quota instead of inflating usage statistics.
            rows = deepcopy(targets.compute_target_recommendations_from_userdata(current, mode).rows)
            for row in rows:
                row['target_key'] = mode
        else:
            chart_count = len(targets._load_candidate_charts(targets.SCORELINE_PATH, targets.SONG_DATA_PATH))
            rows = deepcopy(targets.compute_target_recommendations_from_userdata(
                current, mode, limit=max(1, chart_count)).rows)
            for row in rows:
                row['target_key'] = mode
        pools[mode] = rows
    return pools
