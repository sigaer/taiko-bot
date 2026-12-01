"""Bind the existing Core score estimator to B4, without a new prediction model.

The caller supplies a verified current catalog/score scope and the actual source
observation cutoff. Publication filesystem time is not a last-play timestamp;
missing or stale cutoffs remain missing or stale in the unchanged B4 evaluator.
"""
from copy import deepcopy
from datetime import datetime

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from sakura_taiko_core.recommendation.estimator import (
    EXACT_POOL_MIN, _estimate_with_profile, _exclude_target_records,
    _select_exact_pool,
)

from .actionability import PREDICTION_MODEL, PREDICTION_RULE, SCOPE_FIELDS, evaluate, target_hash
from .cohort_models_r14 import canonical, _number
from .cohort_models_r15 import _crown
from .review_adapter_r12 import digest

VERSION = 'bot-r1.6-personal-core-evidence/1'


def _stamp(value):
    return value.isoformat() if isinstance(value, datetime) else value


def generate_context(row, records, *, calculator, estimator, scope, feature_cutoff, as_of):
    """Compute one independent Core estimate for a bounded selected score row.

This function owns profile construction: both capacity profiles are built with
the target identity excluded. Checking sample identities alone would not prove
that exclusion. The real estimator may retain the target in best_map solely to
report current PB; it must not be removed from that descriptive field.

``scope`` contains the seven B4 fields and verified ``availability``. No chart
hash, cutoff, sample count or confidence is supplied by a fallback constant.
This is intentionally called by the private replay only for a bounded subset,
not by the full candidate-pool loop or the production recommendation path.
"""
    if (canonical(row) is None or _crown(row) or not _number(row.get('target_score'))
            or row.get('is_unplayed') is True or not _number(row.get('score'))):
        raise ValueError('Personal calibration requires a played numeric score target')
    song, course = row['song_id'], row['level']
    profile = estimator.build_score_estimator_profile(
        records, exclude_song_id=song, exclude_level=course)
    identity = _get_recommend_identity_key(song, course, default_ids=profile.default_ids)
    excluded = all(sample.identity != identity for sample in profile.samples)
    estimate = _estimate_with_profile(profile, song, course, today=as_of.date())
    filtered_records = _exclude_target_records(records, exclude_song_id=song,
        exclude_level=course, default_ids=profile.default_ids)
    rating_rows = calculator.compute_all_from_userdata_records(
        filtered_records, profile.rating_path, collapse_duplicate_versions=True)
    samples = [sample for sample in profile.samples if sample.identity != identity]
    exact = _select_exact_pool(samples, course)
    same = len(exact) >= EXACT_POOL_MIN
    stable, pb = estimate.stable, estimate.pb
    binding = {key: scope.get(key) for key in SCOPE_FIELDS}
    action = dict(binding, intent='score_improvement', subtype='score_target',
        horizon='near_term', target_score=row['target_score'])
    if scope.get('chartRevision'):
        action['chartRevision'] = scope['chartRevision']
    action['targetHash'] = target_hash(action)
    evidence = dict(scope=deepcopy(binding),
        identityVerified=scope.get('canonicalChartId') == canonical(row),
        availability=scope.get('availability'), targetSupported=True,
        knownAt=_stamp(as_of), evidenceRefs=[VERSION],
        rating=dict(sampleCount=len(rating_rows), modelVersion='bot-core-v1-ai-top20',
                    scoreRevision=scope.get('scoreRevision')),
        prediction=dict(modelVersion=PREDICTION_MODEL, sufficiencyRuleRef=PREDICTION_RULE,
            canonicalChartId=canonical(row), scoreRevision=scope.get('scoreRevision'),
            stableNeighborCount=stable.neighbor_count if stable else None,
            pbNeighborCount=pb.neighbor_count if pb else None,
            poolKind='same_difficulty' if same else 'pooled',
            targetIdentityExcluded=excluded, dataSufficiency=estimate.data_sufficiency,
            featureCutoff=_stamp(feature_cutoff), generatedAt=_stamp(as_of), knownAt=_stamp(as_of)),
        estimate=dict(stableScore=stable.score if stable else None,
            pbScore=pb.score if pb else None, currentBestScore=estimate.current_score,
            scoreUpperBound=estimate.score_ceiling_35ips,
            reliability=estimate.reliability / 100))
    if scope.get('scoreRevision'):
        evidence['evidenceRefs'].append('score-snapshot:'+scope['scoreRevision'])
    evaluation = evaluate(action, evidence, as_of=as_of)
    return dict(candidateSha256=digest(row), action=action, evidence=evidence,
        familyId='song:'+str(profile.default_ids.get(song, song)),
        diagnostics=dict(version=VERSION, coreDataSufficiency=estimate.data_sufficiency,
            profileConstruction='Core builder exclude_song_id/exclude_level before capacity profiles',
            targetIdentityExcludedFromSamples=excluded,
            selectedPoolCount=len(exact) if same else len(samples),
            observationTimeSemantics='Publication filesystem observation cutoff; not last play or session time',
            generatedAtSemantics='new prediction generation and observation time',
            sourceCutoff=_stamp(feature_cutoff),
            estimateSemantics='personal Core model estimate; not attempts or success probability',
            originalActionability=evaluation))
