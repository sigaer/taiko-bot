"""Re-evaluate every played crown state against the action-specific Core rubric."""
from .contracts import plain
from .crown import _count, next_crown


def _judgements(chart, total):
    keys = ('good_cnt', 'ok_cnt', 'ng_cnt', 'combo_cnt')
    counts = {key: _count(chart.record, key) for key in keys}
    if (type(total) is not int or total <= 0 or any(v is None or v > total for v in counts.values())
            or sum(counts[k] for k in keys[:3]) != total):
        return None
    return dict(counts, total=total)


def eval_core(chart, kind, raw, feature, table, profile):
    from sakura_taiko_core.recommendation import center

    base = dict(exclusion=None, personal_capability=None, difficulty_fit=None,
                remaining_gap=None, action_specific_evidence=None, core=None)
    if kind == 'clear':
        return dict(base, exclusion='verified_gauge_and_requirement_needed')
    if not raw:
        return dict(base, exclusion='no_bound_core_scoring_metadata')
    counts = _judgements(chart, raw.get('max_combo'))
    if counts is None:
        return dict(base, exclusion='incomplete_or_inconsistent_judgements')
    ng, ok = counts['ng_cnt'], counts['ok_cnt']
    combo_gap = counts['total'] - counts['combo_cnt']
    base['action_specific_evidence'] = counts
    if kind == 'full_combo':
        base['remaining_gap'] = dict(bad=ng, combo_gap=combo_gap)
        requirement, exceeds, build = (center._full_combo_required_dims, center._exceeds_full_combo_dim_limits,
                                       center._build_full_combo_row)
        if ng == combo_gap == 0:
            return dict(base, exclusion='full_combo_counters_and_judgements_disagree')
    elif kind == 'dondaful_combo':
        base['remaining_gap'] = dict(ok=ok, bad=ng, non_perfect=ok+ng)
        requirement, exceeds, build = (center._dondaful_required_dims, center._exceeds_dondaful_dim_limits,
                                       center._build_dondaful_row)
        if ok + ng == 0:
            return dict(base, exclusion='dondaful_counters_and_judgements_disagree')
    else:
        raise ValueError('unknown achievement evaluator')
    if not feature or not profile or not table:
        return dict(base, exclusion='missing_personal_profile_or_demand')
    demand = requirement(chart=raw, feature=feature, const_table=table)
    base['personal_capability'] = dict(dimension_capacity=profile.user_dim_capacity,
                                      difficulty_capacity=profile.difficulty_capacity,
                                      played=profile.played_count)
    if not demand:
        return dict(base, exclusion='missing_action_difficulty_requirement')
    over = exceeds(profile, demand)
    base['difficulty_fit'] = dict(chart_constant=feature.get('const'), required_dimensions=demand,
                                  within_dimension_limits=not over)
    if over:
        return dict(base, exclusion='exceeds_action_dimension_limits')
    row = build(chart=raw, entry=plain(chart.record), profile=profile, feature=feature, const_table=table)
    if not row or row['recommend_index'] <= 0:
        return dict(base, exclusion='insufficient_action_specific_index')
    base['core'] = dict(kind=kind, index=row['recommend_index'], gap=row['gap_text'],
                        primary=row['_sort_gap_primary'], secondary=row['_sort_gap_secondary'])
    return base


def prepare(snapshot, *, records, songs_dir, feedback):
    from sakura_taiko_core.recommendation import center
    from taiko_bot.runtime.player.center.recommendation_support import score_prediction_support as support
    from taiko_bot.runtime.player.center.recommendation_support.score_calculator import compute_all_from_userdata_records

    rating, catalog = songs_dir/'rating_structured_with_ids.json', songs_dir/'song_data.json'
    lookup = support._chart_resolver(songs_dir/'taiko_goku_onis.json', catalog)
    features, _, table = support.load_rating_support(rating)
    best = support.build_best_entry_map(records, song_data_path=catalog)
    metadata = {}
    for chart in snapshot.charts:
        key = _count(chart.record, 'song_no'), chart.course
        if key[0] and chart.course in (4, 5):
            raw = lookup(*key, chart.title)
            if raw and (int(raw['id']), int(raw['level'])) == key and not center._is_double_chart(raw):
                metadata[key] = raw
    ratings = compute_all_from_userdata_records(records, rating)
    profile = center.build_user_profile(ratings, best, metadata.values(), features) if ratings else None
    rows = {}
    for chart in snapshot.charts:
        kind = next_crown(chart.record)
        if kind:
            key = _count(chart.record, 'song_no'), chart.course
            rows[chart.chart_id] = dict(kind=kind, **eval_core(chart, kind, metadata.get(key),
                                                              features.get(key), table, profile))
    approved = {cid: item.goal for cid, items in feedback.items() for item in items
                if item.module == 'crown' and item.status == 'ACCEPT'}
    return dict(publication=snapshot.publication, fingerprint=snapshot.fingerprint,
                catalog_revision=snapshot.catalog_revision, rows=rows, approved=approved)
