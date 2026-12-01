"""Logical-chart, current-Bot-Rating queries of observed Agent aggregates.

The selected source center is a neighbouring reference, not a population
recomputed under current Bot constants. Source revisions remain provenance.
"""
from copy import deepcopy
from datetime import datetime
from math import isfinite

from .agent_cohort import AgentSnapshot
from .cohort_evidence_r12 import _position
from .cohort_query_r14 import (
    AGENT_REVISION, NativeSemantics, release_semantics, snapshot_fingerprint,
)

VERSION = 'bot-r1.5-native-query/1'
RATING_DEFINITION = 'current-Bot-official-rating-current-constants-top20'


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def logical_mapping(snapshot, authority=None, *, r14_mapping=None):
    """Map explicit song/course identities without reading TJA or comparing hashes.

    An existing R1.4 catalog binding is sufficient. Revision verification in that
    report is retained solely as historical provenance, never an admission gate.
    """
    catalog = authority.get('charts', {}) if isinstance(authority, dict) else {}
    previous = r14_mapping.get('charts', {}) if isinstance(r14_mapping, dict) else {}
    charts = {}
    for chart in snapshot.charts:
        key = f'{chart.song_id}:{chart.level}'
        canonical = f'song:{chart.song_id}:course:{chart.level}'
        old = previous.get(key, {})
        entry = catalog.get(key, {})
        entry = entry if isinstance(entry, dict) else {}
        explicit = isinstance(authority, dict)
        valid = (entry.get('chartId') == canonical
                 and entry.get('sourceSongId') == chart.song_id
                 and entry.get('difficulty') == chart.level
                 and entry.get('exists') is True
                 and entry.get('policies', {}).get('cn_current_playable', {}).get('eligible') is True) if explicit else (
                     old.get('catalogIdentityStatus') == 'verified'
                     and old.get('canonicalChartId') == canonical
                     and old.get('agentSongId', chart.song_id) == chart.song_id
                     and old.get('agentCourse', chart.level) == chart.level)
        row = deepcopy(old)
        row.update(agentChartKey=key, agentSongId=chart.song_id, agentCourse=chart.level,
            canonicalChartId=canonical, agentChartIdentity=chart.chart_identity,
            agentChartRevision=chart.chart_revision,
            catalogRevision=(authority.get('catalogRevision') if isinstance(authority, dict)
                             else old.get('catalogRevision')),
            chartRevision=old.get('chartRevision', entry.get('chartRevision')),
            sourceHash=old.get('sourceHash', entry.get('sourceHash')),
            producerSourceHash=old.get('producerSourceHash'),
            previousRevisionStatus=old.get('revisionStatus'),
            previousScoreStatus=old.get('scoreStatus'),
            identityStatus='verified' if valid else 'unavailable',
            catalogIdentityStatus='verified' if valid else 'unavailable',
            identityMethod='authoritative-song-id-and-course',
            revisionEqualityRequired=False,
            reasonCodes=[] if valid else ['canonical_catalog_binding_unavailable'])
        charts[key] = row
    return dict(version=VERSION, charts=charts, coverage=dict(inputCharts=len(snapshot.charts),
        logicalIdentityMapped=sum(row['identityStatus'] == 'verified' for row in charts.values())))


def rating_query(bot_rating, snapshots):
    """Choose the closest *existing* center, without historical constant replay.

    Multiple centers use deterministic nearest-center lookup. No quantiles are
    interpolated and no difference between historical/current formulas is hidden.
    """
    result = dict(version=VERSION, status='unavailable', queryEligible=False,
                  botRating=bot_rating, ratingDefinition=RATING_DEFINITION,
                  ratingAuthority='current-Bot', estimated=False,
                  quantilesReweightedForQuery=False)
    if not _finite(bot_rating) or bot_rating < 0:
        return dict(result, reasonCodes=['invalid_bot_rating'])
    snapshots = (snapshots,) if isinstance(snapshots, AgentSnapshot) else snapshots
    available = [s for s in snapshots if isinstance(s, AgentSnapshot)
                 and _finite(s.rating_center) and s.rating_center >= 0
                 and _finite(s.bandwidth) and s.bandwidth > 0] if isinstance(snapshots, (list, tuple)) else []
    if not available:
        return dict(result, reasonCodes=['rating_centers_unavailable'])
    source = min(available, key=lambda s: (abs(bot_rating-s.rating_center), s.rating_center, s.sha256))
    delta = bot_rating-source.rating_center
    result.update(status='observed_neighbor_reference', queryEligible=True,
        artifactSha256=source.sha256, snapshotRevision=source.snapshot,
        agentRatingCenter=source.rating_center, bandwidth=source.bandwidth,
        ratingDistance=abs(delta), signedRatingDistance=delta,
        distanceInBandwidths=abs(delta)/source.bandwidth,
        withinSourceBandwidth=abs(delta) < source.bandwidth,
        availableCenterCount=len({s.rating_center for s in available}),
        sourceRatingDefinition=source.rating_match,
        sourceConstantsEquivalent=False, sourcePlayersRerated=False,
        reasonCodes=['source-center-reference-not-rematched-current-bot-population'])
    return result


def evaluate_native(snapshot, chart_mapping, rating_mapping, *, pb=None,
                    target_score=None, as_of=None, semantics=None):
    """Use valid observed quantiles locally; optional unknowns remain explicit."""
    result = dict(version=VERSION, status='unavailable', grade='Insufficient',
        distribution=None, currentPosition=None, targetPosition=None,
        allowedUses=dict(descriptive=False, ranking=False, targetCalibration=False,
                         targetContext=False, personalPrediction=False, readyNow=False,
                         crownAssessment=False), reasonCodes=[], provenance=None, effectiveModel='M0')

    def reject(reason):
        result['reasonCodes'] = [reason]
        return result

    if not isinstance(snapshot, AgentSnapshot):
        return reject('native_snapshot_missing')
    if not isinstance(chart_mapping, dict) or not isinstance(rating_mapping, dict):
        return reject('mapping_missing')
    semantics = semantics if semantics is not None else release_semantics(snapshot)
    if not isinstance(semantics, NativeSemantics):
        return reject('score_source_semantics_unverified')
    expected = NativeSemantics(semantics.artifact_sha256, semantics.content_sha256,
                              semantics.source_manifest, semantics.source_refs)
    if (semantics != expected or not semantics.source_refs
            or semantics.artifact_sha256 != snapshot.sha256
            or semantics.content_sha256 != snapshot_fingerprint(snapshot)
            or semantics.source_manifest != snapshot.source_manifest
            or not snapshot.package_hashes_verified):
        return reject('source_semantics_content_mismatch')
    rows = [c for c in snapshot.charts if f'{c.song_id}:{c.level}' == chart_mapping.get('agentChartKey')]
    if len(rows) != 1:
        return reject('chart_missing_or_ambiguous')
    chart = rows[0]
    if (chart_mapping.get('catalogIdentityStatus') != 'verified'
            or chart_mapping.get('canonicalChartId') != f'song:{chart.song_id}:course:{chart.level}'):
        return reject('canonical_catalog_binding_unavailable')
    n, ess = chart.distinct_player_count, chart.effective_sample_size
    if (type(n) is not int or n <= 0 or not _finite(ess) or not 0 < ess <= n
            or not all(type(q) is int and q >= 0 for q in (chart.q25, chart.q50, chart.q75))
            or not chart.q25 <= chart.q50 <= chart.q75):
        return reject('invalid_chart_statistics')
    # Recompute the deterministic selection so a stale query cannot claim this
    # distribution belongs to a different center or current-Bot population.
    expected_rating = rating_query(rating_mapping.get('botRating'), snapshot)
    rating_ok = expected_rating['queryEligible'] and all(
        rating_mapping.get(key) == expected_rating.get(key) for key in
        ('status', 'queryEligible', 'artifactSha256', 'agentRatingCenter', 'bandwidth',
         'ratingDefinition', 'ratingDistance'))
    reasons = ['confidence_interval_not_exported', 'matched_population_coverage_not_exported',
               'asof_timezone_unknown', 'crown_observations_not_exported',
               'source-center-reference-not-rematched-current-bot-population']
    if not rating_ok:
        reasons.append('rating_query_unavailable_descriptive_only')
    if n < 5 or ess < 3:
        reasons.append('small_sample_reference')
    distribution = dict(distinctPlayerCount=n, effectiveSampleSize=ess,
        q25=chart.q25, q50=chart.q50, q75=chart.q75, iqr=chart.q75-chart.q25,
        confidenceInterval=None, ratingCoverage=None, asOf=snapshot.as_of,
        sourceRevision=AGENT_REVISION, snapshotRevision=snapshot.snapshot,
        canonicalChartId=chart_mapping['canonicalChartId'],
        chartRevision=chart_mapping.get('chartRevision'), agentChartRevision=chart.chart_revision,
        ratingDefinition=RATING_DEFINITION, sourceRatingDefinition=snapshot.rating_match,
        sourceManifest=snapshot.source_manifest, observationWindow=list(snapshot.observation_range),
        observationWindowMeaning='range-of-selected-account-snapshot-observation-times',
        scoreUnit='CN-R3-total-score', FC=None, DF=None, Clear=None,
        ratingCenter=snapshot.rating_center, bandwidth=snapshot.bandwidth,
        botRating=rating_mapping.get('botRating'), ratingDistance=expected_rating.get('ratingDistance'),
        distanceInBandwidths=expected_rating.get('distanceInBandwidths'),
        withinSourceBandwidth=expected_rating.get('withinSourceBandwidth'),
        ratingMappingKind=rating_mapping.get('status'), ratingMappingEstimated=False,
        dataKind='observed-anonymous-aggregate', quantilesReweightedForQuery=False)
    result.update(status='available', grade='Limited', distribution=distribution,
        currentPosition=_position(pb, chart), targetPosition=_position(target_score, chart),
        allowedUses=dict(descriptive=True, ranking=bool(rating_ok), targetCalibration=bool(rating_ok),
                         targetContext=bool(rating_ok), personalPrediction=False, readyNow=False,
                         crownAssessment=False), reasonCodes=reasons, effectiveModel=None,
        provenance=dict(artifactSha256=snapshot.sha256, contentSha256=semantics.content_sha256,
            sourceReferences=list(semantics.source_refs), canonicalChartId=chart_mapping['canonicalChartId'],
            catalogRevision=chart_mapping.get('catalogRevision'), chartRevision=chart_mapping.get('chartRevision'),
            sourceHash=chart_mapping.get('sourceHash'), agentChartRevision=chart.chart_revision,
            agentChartIdentity=chart.chart_identity, producerSourceHash=chart_mapping.get('producerSourceHash'),
            revisionEqualityRequired=False, identityMethod='authoritative-song-id-and-course',
            observationUnit=semantics.observation_unit, duplicatePolicy=semantics.duplicate_policy,
            missingPolicy=semantics.missing_policy, quantileMethod=semantics.quantile_method,
            timestampSemantics=semantics.timestamp_semantics,
            personalScoreMeaning='personal-best-snapshot-not-play-session',
            interpretation='historical-cross-sectional-pb-reference-not-next-play-forecast',
            targetCalibrationUse='independent-context-requires-personal-evidence',
            ratingQueryStatus=rating_mapping.get('status'), ratingQuery=deepcopy(rating_mapping),
            ratingMappingEstimated=False,
            evaluatedAt=as_of.isoformat() if isinstance(as_of, datetime) else as_of,
            currentFreshness='unknown-timezone-no-absolute-age-assertion'))
    return result
