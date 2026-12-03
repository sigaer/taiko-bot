"""Per-chart native R5.1.3 PB references, independent of frozen R1.2 gates.

Limited references may inform an experimental ranking or target *assessment*.
They never establish a personal target, Ready-Now, a confidence interval, or a
distribution reweighted at a new Rating center. Missing labels stay missing.
"""
from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
from math import isfinite

from .agent_cohort import AgentSnapshot
from .cohort_evidence_r12 import _position
from .rating_mapping_r14 import validate_estimated_coordinate_mapping

VERSION = 'bot-r1.4-native-query/1'
AGENT_REVISION = '1581c0fec9cdb995fc7fa31579897667b15bcc78'
SOURCE_BASE = f'https://github.com/sigaer/taiko-agent/blob/{AGENT_REVISION}/'
SOURCE_REFS = (
    SOURCE_BASE + 'experiments/r4.4-shadow-integration-recommendation-validation/candidate_benchmark/owner_reference.py',
    SOURCE_BASE + 'experiments/r4.2-rating-matched-recommendation-benchmark/historical_replay/replay.py',
    SOURCE_BASE + 'r5/calibration513/diagnose.py',
    SOURCE_BASE + 'r5/calibration513/run.py',
    SOURCE_BASE + 'r5/calibration513/README.md',
)
NATIVE_SHA256 = 'b736cb99e05be452d1a637c0e2e588708a5d46f7c2ad9d93e633d90746ae9654'
# Content digest of the decoded, checksum-verified release, filled from bounded
# read-only verification. It prevents reusing a release contract after row edits.
NATIVE_CONTENT_SHA256 = 'c8eeea83cbc396fd201502db0f1d12a265e8476eb9d410ac052f4d7a5288885a'


def snapshot_fingerprint(snapshot):
    if not isinstance(snapshot, AgentSnapshot):
        return None
    body = asdict(snapshot)
    body.pop('sha256')
    body.pop('package_hashes_verified')
    raw = json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class NativeSemantics:
    """Reviewed source contract, bound to aggregate bytes and parsed contents."""
    artifact_sha256: str
    content_sha256: str
    source_manifest: str
    source_refs: tuple[str, ...]
    score_definition: str = 'CN-frozen-R3-total-score'
    observation_unit: str = 'one-visible-personal-best-per-distinct-account-canonical-chart'
    duplicate_policy: str = 'latest-full-before-cutoff-exclude-tied-snapshot-and-chart-collisions'
    missing_policy: str = 'absent-is-unknown-excluded-not-zero'
    timestamp_semantics: str = 'producer-local-naive-timezone-unknown'
    quantile_method: str = 'weighted-inverse-empirical-cdf'


def release_semantics(snapshot):
    """Only the reviewed anonymous release gets the built-in source contract."""
    if (not isinstance(snapshot, AgentSnapshot) or not snapshot.package_hashes_verified
            or snapshot.sha256 != NATIVE_SHA256
            or snapshot_fingerprint(snapshot) != NATIVE_CONTENT_SHA256):
        return None
    return NativeSemantics(snapshot.sha256, NATIVE_CONTENT_SHA256,
                           snapshot.source_manifest, SOURCE_REFS)


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def evaluate_native(snapshot, chart_mapping, rating_mapping, *, pb=None,
                    target_score=None, as_of=None, semantics=None):
    """Query one exactly mapped chart; unknown coverage is never inferred from 64.

The broad fallback's account count is a different sample and cannot be the
denominator for chart coverage. IQR describes dispersion, not uncertainty of
the median. Sufficient is reserved for a complete uncertainty/coverage export;
this v1 export can provide Limited evidence but does not contain those fields.
"""
    result = dict(version=VERSION, status='unavailable', grade='Insufficient',
                  distribution=None, currentPosition=None, targetPosition=None,
                  allowedUses=dict(descriptive=False, ranking=False,
                                   targetCalibration=False, personalPrediction=False,
                                   readyNow=False, crownAssessment=False),
                  reasonCodes=[], provenance=None, effectiveModel='M0')

    def reject(*reasons):
        result['reasonCodes'] = list(dict.fromkeys(reasons))
        return result

    if not isinstance(snapshot, AgentSnapshot):
        return reject('native_snapshot_missing')
    if not isinstance(chart_mapping, dict) or not isinstance(rating_mapping, dict):
        return reject('mapping_missing')
    semantics = semantics if semantics is not None else release_semantics(snapshot)
    if not isinstance(semantics, NativeSemantics):
        return reject('score_source_semantics_unverified')
    expected_semantics = NativeSemantics(semantics.artifact_sha256,
        semantics.content_sha256, semantics.source_manifest, semantics.source_refs)
    if (semantics != expected_semantics or not semantics.source_refs
            or semantics.artifact_sha256 != snapshot.sha256
            or semantics.content_sha256 != snapshot_fingerprint(snapshot)
            or semantics.source_manifest != snapshot.source_manifest
            or not snapshot.package_hashes_verified):
        return reject('source_semantics_content_mismatch')
    matching = [c for c in snapshot.charts
                if f'{c.song_id}:{c.level}' == chart_mapping.get('agentChartKey')]
    if len(matching) != 1:
        return reject('chart_missing_or_ambiguous')
    chart = matching[0]
    reasons = []
    for key in ('identityStatus', 'revisionStatus', 'scoreStatus'):
        if chart_mapping.get(key) != 'verified':
            reasons.append(key + '_unverified')
    if (chart_mapping.get('agentChartIdentity') != chart.chart_identity
            or chart_mapping.get('agentChartRevision') != chart.chart_revision):
        reasons.append('agent_chart_binding_mismatch')
    for key in ('canonicalChartId', 'catalogRevision', 'chartRevision', 'sourceHash'):
        if not isinstance(chart_mapping.get(key), str) or not chart_mapping[key]:
            reasons.append(key + '_missing')
    estimated_coordinate = validate_estimated_coordinate_mapping(rating_mapping, snapshot)
    rating_verified = not (rating_mapping.get('queryEligible') is not True
            or (rating_mapping.get('status') not in ('exact', 'nearby_source_reference')
                and not estimated_coordinate)
            or rating_mapping.get('artifactSha256') != snapshot.sha256
            or rating_mapping.get('agentRatingCenter') != snapshot.rating_center
            or rating_mapping.get('bandwidth') != snapshot.bandwidth)
    if reasons:
        return reject(*reasons)
    n, ess, iqr = chart.distinct_player_count, chart.effective_sample_size, chart.q75-chart.q25
    if (type(n) is not int or n < 1 or not _finite(ess) or not 0 < ess <= n
            or not all(type(q) is int and q >= 0 for q in (chart.q25, chart.q50, chart.q75))
            or not chart.q25 <= chart.q50 <= chart.q75):
        return reject('invalid_chart_statistics')
    if n < 5 or ess < 3:
        return reject('insufficient_distinct_players_or_effective_samples')
    # Provisional pilot evidence-use gates, not calibrated confidence levels.
    strong_sample = n >= 30 and ess >= 20 and iqr <= 200000
    reasons = ['confidence_interval_not_exported', 'matched_population_coverage_not_exported',
               'asof_timezone_unknown', 'crown_observations_not_exported']
    if not strong_sample:
        reasons.append('descriptive_only_sample_or_dispersion')
    if not rating_verified:
        reasons.append('rating_query_unverified_source_center_description_only')
    if rating_mapping.get('status') == 'nearby_source_reference':
        reasons.append('nearby_source_center_sensitivity_not_rematched_distribution')
    if estimated_coordinate:
        reasons.append('estimated_producer_constants_attribution_sensitivity_experiment')
    distribution = dict(distinctPlayerCount=n, effectiveSampleSize=ess,
        q25=chart.q25, q50=chart.q50, q75=chart.q75, iqr=iqr,
        confidenceInterval=None, ratingCoverage=None, asOf=snapshot.as_of,
        sourceRevision=AGENT_REVISION, snapshotRevision=snapshot.snapshot,
        canonicalChartId=chart_mapping['canonicalChartId'],
        chartRevision=chart_mapping['chartRevision'],
        ratingDefinition=rating_mapping.get('ratingDefinition'),
        sourceManifest=snapshot.source_manifest, observationWindow=list(snapshot.observation_range),
        observationWindowMeaning='range-of-selected-account-snapshot-observation-times',
        scoreUnit='CN-R3-total-score', FC=None, DF=None, Clear=None,
        ratingCenter=snapshot.rating_center, bandwidth=snapshot.bandwidth,
        ratingMappingKind=rating_mapping.get('status', 'unavailable'),
        ratingMappingEstimated=rating_mapping.get('estimated') is True,
        dataKind='observed-anonymous-aggregate', quantilesReweightedForQuery=False)
    result.update(status='available', grade='Limited', distribution=distribution,
        currentPosition=_position(pb, chart), targetPosition=_position(target_score, chart),
        allowedUses=dict(descriptive=True, ranking=strong_sample and rating_verified,
                         targetCalibration=strong_sample and rating_verified, personalPrediction=False,
                         readyNow=False, crownAssessment=False),
        reasonCodes=reasons, effectiveModel=None,
        provenance=dict(artifactSha256=snapshot.sha256,
            contentSha256=semantics.content_sha256, sourceReferences=list(semantics.source_refs),
            canonicalChartId=chart_mapping['canonicalChartId'],
            catalogRevision=chart_mapping['catalogRevision'], chartRevision=chart_mapping['chartRevision'],
            sourceHash=chart_mapping['sourceHash'], observationUnit=semantics.observation_unit,
            duplicatePolicy=semantics.duplicate_policy, missingPolicy=semantics.missing_policy,
            quantileMethod=semantics.quantile_method, timestampSemantics=semantics.timestamp_semantics,
            personalScoreMeaning='personal-best-snapshot-not-play-session',
            interpretation='historical-cross-sectional-pb-reference-not-next-play-forecast',
            targetCalibrationUse='independent-context-requires-personal-evidence',
            ratingQueryStatus=rating_mapping.get('status', 'unavailable'),
            ratingMappingEstimated=rating_mapping.get('estimated') is True,
            ratingCoordinateEvidence={key: rating_mapping.get(key) for key in
                ('legacyConfigSha256', 'currentConfigSha256', 'inputRecordsSha256', 'legacyManifestSha256',
                 'legacyManifestVerified', 'legacyCenterReproduced',
                 'producerConstantsBindingVerified', 'legacyQueryRating', 'botRating')}
                if estimated_coordinate else None,
            evaluatedAt=as_of.isoformat() if isinstance(as_of, datetime) else as_of,
            currentFreshness='unknown-timezone-no-absolute-age-assertion'))
    return result
