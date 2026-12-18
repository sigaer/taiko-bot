"""Next observed score badge, using Core's scoreline, target owner and rank gate."""
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from .inputs import read
from pathlib import Path

from sakura_taiko_core.recommendation import center, estimator
from sakura_taiko_core.chart.scoreline_dataset import build_chart_index
from sakura_taiko_core.score.forecast import build_chart_performance_forecast

from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.scoring_r18 import ROLL_SPEED_IPS
from .contracts import EvidenceBundle, ModuleResult, RecommendationAction, RecommendationLifecycle, plain

# best_score_rank uses 2..8 for 白粹 through 极. The Bot's existing reach
# evaluator supports exactly the four targets beginning with 金雅.
RANK_TARGET = dict(enumerate(center.SCORE_TARGET_ORDER, start=5))
RANK_DISPLAY = {4: '银粹', **{rank: center.TARGET_DISPLAY[key] for rank, key in RANK_TARGET.items()}}


def _int(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    return None


def next_flag(record):
    rank = _int(record.get('best_score_rank'))
    if rank is None or rank + 1 not in RANK_TARGET:
        return None
    return rank + 1, RANK_TARGET[rank + 1]


def _b4(chart, target_rank, threshold, source_hash, as_of):
    """Re-evaluate the concrete chart/rank/threshold against its original V1 evidence."""
    forecast = chart.evidence.get('prediction', {}).get('V1', {})
    raw = forecast.get('evidence') or {}
    scope = raw.get('scope', {})
    if (forecast.get('status') != 'available' or forecast.get('referenceRollSpeedIPS') != ROLL_SPEED_IPS
            or scope.get('canonicalChartId') != chart.chart_id or scope.get('sourceHash') != source_hash
            or raw.get('estimate', {}).get('currentBestScore') != chart.current_pb
            or chart.evidence.get('decision', {}).get('confidence') not in ('Medium', 'High')):
        return None
    evidence = plain(raw)
    authority = 'core:scoreline:' + source_hash
    evidence['rankRequirement'] = dict(authorityRef=authority, rank=target_rank, scoreThreshold=threshold)
    evidence['evidenceRefs'].append(authority)
    action = dict(scope, intent='score_improvement', subtype='rank_upgrade', horizon='near_term',
                  target_score=threshold, target=dict(kind='rank', rank=target_rank, threshold=threshold))
    action['targetHash'] = target_hash(action)
    result = evaluate(action, evidence, as_of=as_of)
    if result['readiness'] not in ('ready_now', 'reasonable_stretch'):
        return None
    return dict(familyId=chart.family, song_id=_int(chart.record['song_no']), action=action, actionability=result)


def _profile(records, songs_dir, today):
    """Index released metadata once. Only played chart identities enter the profile."""
    from taiko_bot.runtime.player.center.recommendation_support import score_prediction_support as support
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    from .scoring_policy import offline_roll_policy

    songs = Path(songs_dir)
    catalog = songs / 'song_data.json'
    best = support.build_best_entry_map(records, song_data_path=catalog)
    titles = support.load_song_title_keys(catalog)
    features, by_title, table = support.load_rating_support(songs / 'rating_structured_with_ids.json')
    default_ids, _ = identity_inputs(catalog)
    played, _ = build_chart_index(row for row in read(songs / 'taiko_goku_onis.json')
                                      if (_int(row.get('id')), _int(row.get('level'))) in best)
    with offline_roll_policy():
        samples = estimator._build_history_samples(best, titles, features, by_title, table,
                                                  default_ids=default_ids, chart_by_key=played, today=today)
    from taiko_bot.recommendation_pilot.history_index import indexed
    # Per-chart V1 capacity from the original grouped forecast is supplied below.
    return estimator.ScoreEstimatorProfile(user_profile=None, stable_profile=None, pb_profile=None, best_map=best,
        title_keys_by_id=titles, features_by_key=features, features_by_title_level=by_title, const_table=table,
        samples=indexed(samples), chart_by_key=played, default_ids=default_ids)


def _core_row(chart, metadata, profile, target_key, today):
    """Run the same reach/target-band evaluator used by the center Bot.

    Reuse its frozen family-excluded V1 forecast and supported scoreline bands.
    The roll reference is fixed at 20 for both reach requirements and forecast.
    """
    v1 = chart.evidence['prediction']['V1']
    song_id = _int(chart.record['song_no'])
    feature = estimator.resolve_chart_feature(song_id=song_id, level=chart.course,
        title_key=profile.title_keys_by_id.get(song_id, ''), features_by_key=profile.features_by_key,
        features_by_title_level=profile.features_by_title_level)
    capacity = v1.get('capacity', {}).get('stable')
    if not feature or not capacity:
        return None
    bound = replace(profile, stable_profile=center.UserProfile(**plain(capacity)))
    context = replace(estimator._target_reach_context(bound, metadata, feature),
                      roll_speed_ips=ROLL_SPEED_IPS, used_roll_evidence=False)
    forecast = build_chart_performance_forecast(song_id=song_id, level=chart.course,
        stable_score=v1['stableScoreEstimate'], pb_score=v1['predictedPB'], score_ceiling=v1['scoreCeiling'],
        reliability=v1['reliability'] * 100, data_sufficiency=v1['dataSufficiency'])
    if forecast.is_hard_mismatch:
        return None
    entry = plain(chart.record)
    reaches = {}
    running = 1.0
    for key in center.SCORE_TARGET_ORDER:
        score = _int(metadata['rating_scores'].get(key))
        if not score:
            continue
        reach = estimator._estimate_target_reach(profile=bound, context=context, chart=metadata, feature=feature,
            entry=entry, target_score=score, forecast=forecast, today=today)
        if reach is not None:
            running = min(running, reach.likelihood)
            reaches[key] = replace(reach, likelihood=running, three_attempt_probability=running)
    return center._build_owned_score_target_row_from_reach(chart=metadata, entry=entry,
                                                            requested_target_key=target_key, reaches_by_target=reaches)


def prepare(snapshot, *, records, songs_dir, profile=None):
    """Offline precomputation for this Publication and catalog only."""
    as_of = datetime.fromisoformat(snapshot.as_of)
    if profile is None:
        profile = _profile(records, songs_dir, as_of.date())
    results = {}
    for chart in snapshot.charts:
        step = next_flag(chart.record)
        if not step or type(chart.current_pb) is not int or chart.current_pb <= 0 or _int(chart.record.get('high_score')) != chart.current_pb:
            continue
        metadata = profile.chart_by_key.get((_int(chart.record.get('song_no')), chart.course))
        if not metadata:
            continue
        rank, key = step
        threshold = _int(metadata.get('rating_scores', {}).get(key))
        if not threshold or threshold <= chart.current_pb:
            continue
        source_hash = digest(metadata)
        if not _b4(chart, rank, threshold, source_hash, as_of):
            continue
        row = _core_row(chart, metadata, profile, key, as_of.date())
        if row:
            results[chart.chart_id] = dict(rank=rank, key=key, threshold=threshold, source=source_hash,
                score=chart.current_pb, evaluator_index=row['recommend_likelihood'],
                band_index=row['target_band_likelihood'], publication=snapshot.publication,
                fingerprint=snapshot.fingerprint, catalog=snapshot.catalog_revision)
    return results


def generate(snapshot):
    rows = snapshot.context.get('flag_rows', {})
    as_of = datetime.fromisoformat(snapshot.as_of)
    rejection = Counter()
    results = []
    for chart in snapshot.charts:
        step = next_flag(chart.record)
        if not step:
            rejection['completed_or_no_evaluated_next_rank'] += 1
            continue
        rank, key = step
        row = rows.get(chart.chart_id, {})
        if (row.get('publication') != snapshot.publication or row.get('fingerprint') != snapshot.fingerprint
                or row.get('catalog') != snapshot.catalog_revision or row.get('key') != key
                or row.get('rank') != rank or row.get('score') != chart.current_pb
                or _int(chart.record.get('high_score')) != chart.current_pb):
            rejection['missing_or_unbound_core_evaluation'] += 1
            continue
        threshold = _int(row.get('threshold'))
        b4 = _b4(chart, rank, threshold, row['source'], as_of)
        if not b4:
            rejection['insufficient_personal_evidence'] += 1
            continue
        ready = b4['actionability']['readiness'] == 'ready_now'
        summary = '个人稳定估分覆盖该分数线' if ready else '目标在个人小幅挑战范围内'
        badge = RANK_DISPLAY[rank]
        action = RecommendationAction('flag', chart.chart_id, 'flag_' + key,
            f'{RANK_DISPLAY[rank - 1]}，当前 {chart.current_pb} 分', f'取得{badge}',
            f'距下一档{badge}差 {threshold - chart.current_pb} 分', EvidenceBundle('高' if ready else '中', summary,
                dict(observedRank=rank - 1, targetRank=rank, scoreline=threshold,
                     b4ValidUntil=(datetime.fromisoformat(chart.evidence['prediction']['V1']['evidence']['prediction']['featureCutoff'])
                                   + timedelta(days=30)).isoformat(),
                     evaluator='core-score-target-reach', rollSpeedIPS=ROLL_SPEED_IPS), b4),
            RecommendationLifecycle('best_score_rank', rank), target=threshold)
        results.append(((not ready, -row['evaluator_index'], -row['band_index'], chart.chart_id), action))
    results.sort(key=lambda item: item[0])
    return ModuleResult('flag', tuple(action for _, action in results),
        dict(evaluatedCoreRows=len(rows), eligible=len(results), exclusions=dict(rejection)))
