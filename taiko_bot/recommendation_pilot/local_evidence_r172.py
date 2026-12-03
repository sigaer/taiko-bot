"""Local-first source selection for the unchanged recommendation experiments.

Account PB aggregation is owned by local_cohort_r172. This adapter binds those
anonymous statistics to the catalog and keeps Agent references independent.
Neither source supplies personal reachability or a B4 actionability decision.
"""
from copy import deepcopy
from math import isfinite
import re

VERSION = 'bot-r1.7.2-local-evidence/1'
LOCAL_SOURCE = 'local-userdata'
AGENT_SOURCE = 'agent-export'
_CHART = re.compile(r'song:([1-9][0-9]*):course:([1-5])\Z')


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _valid_distribution(value):
    if not isinstance(value, dict):
        return False
    n, ess = value.get('distinctPlayerCount'), value.get('effectiveSampleSize')
    quantiles = [value.get(k) for k in ('q25', 'q50', 'q75')]
    return (value.get('status') == 'available' and type(n) is int and n > 0
            and _number(ess) and 0 < ess <= n + 1e-8
            and all(_number(q) for q in quantiles) and quantiles == sorted(quantiles))


def _uses(descriptive=False, eligible=False):
    return dict(descriptive=descriptive, ranking=eligible, targetCalibration=eligible,
                targetContext=eligible, personalPrediction=False, readyNow=False,
                crownAssessment=False)


def local_evidence(aggregate_chart, authority_entry, *, catalog_revision=None, provenance=None):
    """Adapt a LocalCohortIndex.query result; revision differences never gate it.

    The catalog entry uses the existing authority's sourceSongId/difficulty and
    cn_current_playable policy. Small samples remain descriptive; the sample
    threshold permits experimental ranking, not a confidence/attainment claim.
    Source timestamps and revisions must come from the read-only capture.
    """
    result = dict(version=VERSION, source=LOCAL_SOURCE, status='unavailable',
                  grade='Insufficient', distribution=None, overallDistribution=None,
                  conditionedDistribution=None, currentPosition=None, targetPosition=None,
                  allowedUses=_uses(), reasonCodes=[], provenance=None, effectiveModel='M0')

    def reject(reason):
        return dict(result, reasonCodes=[reason])

    if not isinstance(aggregate_chart, dict):
        return reject('local_chart_reference_missing')
    canonical = aggregate_chart.get('canonicalChartId')
    match = _CHART.fullmatch(canonical) if isinstance(canonical, str) else None
    entry = authority_entry if isinstance(authority_entry, dict) else {}
    policy = entry.get('policies', {}).get('cn_current_playable', {})
    if (not match or entry.get('chartId') != canonical
            or entry.get('sourceSongId') != int(match[1])
            or entry.get('difficulty') != int(match[2])
            or entry.get('exists') is not True or policy.get('eligible') is not True):
        return reject('canonical_catalog_binding_unavailable')
    if aggregate_chart.get('ownerExcluded') is not True:
        return reject('owner_exclusion_not_confirmed')
    overall, conditioned = (aggregate_chart.get(k) for k in ('overall', 'conditioned'))
    overall_valid, conditioned_valid = map(_valid_distribution, (overall, conditioned))
    eligible = bool(conditioned_valid and conditioned['distinctPlayerCount'] >= 5
                    and conditioned['effectiveSampleSize'] >= 3)
    center, bandwidth = aggregate_chart.get('ratingCenter'), aggregate_chart.get('bandwidth')
    if not _number(center) or not _number(bandwidth) or bandwidth <= 0:
        return reject('invalid_local_rating_query')
    if aggregate_chart.get('ratingDefinition') != 'current-Bot-official-rating-current-constants-top20':
        return reject('current_bot_rating_definition_missing')
    source = provenance if isinstance(provenance, dict) else {}
    # Explicit allow-list prevents accidental copying of reader account state.
    source = {k:deepcopy(source[k]) for k in (
        'sourceRevision', 'snapshotRevision', 'asOf', 'observationWindow',
        'timestampSemantics', 'ratingConfigSha256', 'sourceManifestSha256',
        'duplicatePolicy', 'sourceReferences') if k in source}
    source.update(canonicalChartId=canonical, catalogRevision=catalog_revision,
        chartRevision=entry.get('chartRevision'), sourceHash=entry.get('sourceHash'),
        revisionEqualityRequired=False, identityMethod='authoritative-song-id-and-course',
        observationUnit=aggregate_chart.get('observationUnit'),
        missingPolicy=aggregate_chart.get('missingMeaning'), ownerExcluded=True,
        targetChartInPrimaryRating=aggregate_chart.get('targetChartInPrimaryRating'),
        quantileMethod=conditioned.get('quantileMethod') if isinstance(conditioned, dict) else None,
        interpretation='cross-sectional-account-PB-reference-not-next-play-forecast',
        targetCalibrationUse='independent-context-requires-personal-evidence',
        currentFreshness='account-snapshot-observation-times-not-play-times')
    distribution = None
    if conditioned_valid:
        distribution = dict(deepcopy(conditioned), canonicalChartId=canonical,
            chartRevision=entry.get('chartRevision'), ratingCenter=center, botRating=center,
            ratingDistance=0.0, bandwidth=bandwidth, ratingDefinition=aggregate_chart['ratingDefinition'],
            scoreUnit='CN-R3-total-score', dataKind='observed-anonymous-aggregate',
            quantilesReweightedForQuery=True, ratingCoverage=conditioned.get('coverage'),
            sourceRevision=source.get('sourceRevision'), snapshotRevision=source.get('snapshotRevision'),
            asOf=source.get('asOf'), confidenceInterval=None)
    reasons = ['confidence_interval_not_estimated', 'local_accounts_not_all_game_players',
               'chart_inclusive_rating_association_not_causal']
    if not conditioned_valid:
        reasons.append('local_conditioned_distribution_missing_or_invalid')
    elif not eligible:
        reasons.append('small_sample_descriptive_only')
    result.update(status='available' if eligible else 'descriptive_only' if overall_valid or conditioned_valid else 'unavailable',
        grade='Limited' if eligible else 'Insufficient', distribution=distribution,
        overallDistribution=deepcopy(overall) if overall_valid else None,
        conditionedDistribution=deepcopy(conditioned) if conditioned_valid else None,
        currentPosition=deepcopy(conditioned.get('currentPosition')) if conditioned_valid else None,
        targetPosition=deepcopy(conditioned.get('targetPosition')) if conditioned_valid else None,
        leaveChartOutSensitivity=deepcopy(aggregate_chart.get('leaveChartOutSensitivity')),
        allowedUses=_uses(overall_valid or conditioned_valid, eligible), reasonCodes=reasons,
        provenance=source, effectiveModel=None if eligible else 'M0')
    return result


def _eligible(evidence):
    if not isinstance(evidence, dict) or evidence.get('status') != 'available':
        return False
    ref = evidence.get('distribution')
    quantiles = [ref.get(k) for k in ('q25', 'q50', 'q75')] if isinstance(ref, dict) else []
    return bool(quantiles and all(_number(q) for q in quantiles) and quantiles == sorted(quantiles)
                and any(evidence.get('allowedUses', {}).get(use) is True
                        for use in ('ranking', 'targetContext', 'targetCalibration')))


def _comparison(evidence):
    if not isinstance(evidence, dict):
        return dict(status='unavailable', reasonCodes=['source_record_missing'])
    return {k:deepcopy(evidence[k]) for k in ('status', 'grade', 'distribution',
        'overallDistribution', 'conditionedDistribution', 'leaveChartOutSensitivity',
        'reasonCodes', 'provenance') if k in evidence}


def select_evidence(local=None, agent=None):
    """Prefer eligible local references; retain Agent as a separate fallback.

    No cross-source quantile, count, ESS or population union is calculated.
    Source comparisons are report evidence, not additional model inputs.
    """
    if _eligible(local):
        selected, chosen, reason = LOCAL_SOURCE, local, 'local_conditioned_reference_preferred'
    elif _eligible(agent):
        selected, chosen, reason = AGENT_SOURCE, agent, 'local_not_ranking_eligible_agent_fallback'
    else:
        selected, chosen, reason = None, local or agent, 'no_ranking_eligible_reference'
    result = deepcopy(chosen) if isinstance(chosen, dict) else dict(
        status='unavailable', grade='Insufficient', distribution=None, allowedUses=_uses(), effectiveModel='M0')
    # A reference, including one loaded from an older export, never authorizes
    # personal/crown prediction or Ready-Now in this adapter.
    result.setdefault('allowedUses', {}).update(personalPrediction=False, readyNow=False, crownAssessment=False)
    result['sourceSelection'] = dict(version=VERSION, selectedSource=selected, reason=reason,
        sourcesMerged=False, crossSourceAccountDeduplication='unavailable-not-pooled',
        localRankingEligible=_eligible(local), agentRankingEligible=_eligible(agent))
    result['sourceComparison'] = {LOCAL_SOURCE:_comparison(local), AGENT_SOURCE:_comparison(agent)}
    return result


def build_evidence_map(local_by_chart, authority, agent_by_chart=None, *, provenance=None):
    """Build one model reference per chart, with separate source audits."""
    agents = agent_by_chart or {}
    entries = authority.get('charts', {})
    result = {}
    for chart in sorted(set(local_by_chart) | set(agents)):
        match = _CHART.fullmatch(chart)
        key = f'{match[1]}:{match[2]}' if match else None
        local = local_evidence(local_by_chart.get(chart), entries.get(key),
            catalog_revision=authority.get('catalogRevision'), provenance=provenance)
        result[chart] = select_evidence(local, agents.get(chart))
    return result
