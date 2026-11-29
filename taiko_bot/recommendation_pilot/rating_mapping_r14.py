"""Source-pinned Agent V1 coordinate bridge; never relocate a one-center kernel.

The producer imports the same Bot Core implementation. Constants are a separate
input revision: equality of the Python formula does not prove catalog equality.
No individual peer records, player identifiers or new Rating formula are used.
"""
from math import isfinite
import hashlib
import json
import re

from .cohort import RATING_DEFINITION

VERSION = 'bot-r1.4-rating-mapping/1'
AGENT_REVISION = '1581c0fec9cdb995fc7fa31579897667b15bcc78'
AGENT_BOT_REVISION = '38a47d882a48883cda91ca27f778adfd8ddb2ef9'
BOT_FORMULA_REVISION = 'sha256:83abaa3c046a15bde771775babc77951414355e96146e29747eaea919b4acb58'
PRODUCER_PATH = 'experiments/r4.4-shadow-integration-recommendation-validation/candidate_benchmark/owner_reference.py'
PRODUCER_BLOB = 'f5ccac70d3f40e4d5de7c036739b7acbf012f432'
SOURCE_URL = f'https://github.com/sigaer/taiko-agent/blob/{AGENT_REVISION}/{PRODUCER_PATH}'


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def rating_contract():
    """Public source-derived definitions, distinct from artifact input validation."""
    return dict(version=VERSION, ratingDefinition=RATING_DEFINITION,
                formulaRevision=BOT_FORMULA_REVISION, agentRevision=AGENT_REVISION,
                agentBotRevision=AGENT_BOT_REVISION, producerBlob=PRODUCER_BLOB,
                source=SOURCE_URL, formulaEquivalent=True,
                accuracy='comprehensive:(great+0.5*good)/notes; DF override=1; minimum=0.75',
                perChart='Core calc_y + lookup_const_score + compute_P/Q/AI',
                selection='AI_rating descending; top20; course>=4; preserve song versions',
                aggregation='top20 median with existing Core top-value compensation',
                weights=[.4 / 5] * 5 + [.3 / 5] * 5 + [.2 / 6] * 6 + [.1 / 4] * 4,
                compensation=dict(fullMedian=15.270459, fullAverage=15.299638,
                                  threshold=14.58, maximum=15.5),
                kernel='compact-quadratic:1-(abs(r-center)/bandwidth)^2',
                bandwidth=1.0, support='abs(r-center)<bandwidth',
                duplicatePlayers='one latest explicit full snapshot strictly before cutoff per account; '
                                 'exclude owner and conflicting same-time snapshot hashes',
                duplicateCharts='exclude repeated song/course keys and canonical chart collisions',
                observationUnit='distinct account PB snapshot, not a play session',
                rangeMeaning='peer observation timestamps, not a Rating interval',
                missing='missing exported chart means unknown, not zero/unplayed')


def kernel_weight(rating, center, bandwidth=1.0):
    """Published weight for diagnostics; does not reconstruct missing peer weights."""
    if not all(_number(v) for v in (rating, center, bandwidth)) or bandwidth <= 0:
        raise ValueError('Invalid kernel coordinates')
    distance = abs(rating - center)
    return 0.0 if distance >= bandwidth else 1 - (distance / bandwidth) ** 2


def map_rating_query(bot_rating, snapshot, *, constants_equivalent=False,
                     query_definition=RATING_DEFINITION, allow_nearby_reference=False):
    """Bind a Bot query to the exported center only after matching input semantics.

    ``constants_equivalent`` is supplied by the independently verified constants
    manifest/content comparison, never inferred from names or close Rating values.
    A nonmatching center needs another exported center or joint distribution;
    being inside kernel support does not permit reusing its quantiles as exact.
    """
    center, bandwidth = snapshot.rating_center, snapshot.bandwidth
    reasons = []
    if query_definition != RATING_DEFINITION:
        reasons.append('rating_definition_mismatch')
    if constants_equivalent is not True:
        reasons.append('rating_constants_equivalence_unverified')
    if not snapshot.package_hashes_verified:
        reasons.append('artifact_integrity_unverified')
    valid = _number(bot_rating) and _number(center) and _number(bandwidth) and bandwidth == 1.0
    if not valid:
        reasons.append('invalid_or_unsupported_rating_coordinates')
    nearby = (valid and allow_nearby_reference is True
              and 1e-9 < abs(bot_rating-center) <= .1 * bandwidth)
    if valid and abs(bot_rating - center) > 1e-9 and not nearby:
        reasons.append('single_center_cannot_reweight_query')
    eligible = not reasons
    status = ('nearby_source_reference' if nearby else 'exact') if eligible else 'unavailable'
    return dict(version=VERSION, status=status,
                queryEligible=eligible, estimated=False, formulaEquivalent=True,
                queryMatched=eligible and not nearby,
                constantsEquivalent=constants_equivalent is True,
                artifactSha256=snapshot.sha256, agentRatingCenter=center,
                botRating=bot_rating if _number(bot_rating) else None,
                ratingDefinition=query_definition, formulaRevision=BOT_FORMULA_REVISION,
                bandwidth=bandwidth, kernelSupport=[center-bandwidth, center+bandwidth]
                if valid else None, supportBounds='exclusive',
                ratingDistance=abs(bot_rating-center) if valid else None,
                evidenceUse=('nearby-source-distribution-only' if nearby else 'rating-matched-score-reference')
                if eligible else 'unavailable',
                nearbyPolicy='experimental:max-center-drift=0.1*bandwidth; unchanged source quantiles',
                reasonCodes=reasons, source=SOURCE_URL,
                limitations=['A single center cannot identify a Rating-to-score curve.',
                             'Kernel support is not an interval of interchangeable queries.',
                             'Scalar Rating equality alone does not verify constant revisions.',
                             'Nearby source reference is not a recentered or interpolated query distribution.'])


def bot_rating_from_records(records, config, const_table, *, duplicate_groups=(), default_ids=None):
    """Reuse authoritative Core exactly; caller supplies authorized personal inputs.

    This is a current-snapshot Bot query. Producer temporal visibility must be
    enforced separately when replaying a producer cutoff; snapshots are not sessions.
    """
    from sakura_taiko_core.score.calculation import _compute_results_from_userdata_records
    from sakura_taiko_core.rating.v1 import aggregate_topN_value
    results = _compute_results_from_userdata_records(
        records, config, const_table, collapse_duplicate_versions=False,
        duplicate_groups=duplicate_groups, default_ids=default_ids)
    return aggregate_topN_value(results, 'AI_rating', 20) if results else None


def estimate_legacy_coordinate(records, current_config, legacy_raw, snapshot, *,
                               legacy_manifest, source_reference,
                               duplicate_groups=(), default_ids=None):
    """Personal coordinate replay against a manifest-verified legacy candidate.

    This is *estimated provenance*, not a proven exported input revision. The
    exact local recomputation is useful for experiments without claiming that
    unobserved peers have been rerated. No global scalar offset is fitted.
    Returns only aggregate diagnostics; callers must keep personal coordinates
    in their private review material.
    """
    from sakura_taiko_core.rating.v1 import build_const_table, aggregate_topN_value
    from sakura_taiko_core.score.calculation import _compute_results_from_userdata_records
    failure = dict(version=VERSION, status='unavailable', queryEligible=False,
                   estimated=True, queryMatched=False, constantsEquivalent=False,
                   artifactSha256=snapshot.sha256,
                   reasonCodes=['legacy_coordinate_input_unverified'])
    try:
        entry = legacy_manifest['datasets']['rating_structured_with_ids']
        digest = hashlib.sha256(legacy_raw).hexdigest()
        if (len(legacy_raw) > 8 * 1024 * 1024 or entry['size'] != len(legacy_raw)
                or entry['sha256'] != digest or not isinstance(source_reference, str)
                or not source_reference.strip()):
            return failure
        legacy = json.loads(legacy_raw)
        def index(cfg):
            rows = list(cfg['songs'].values())
            pairs = [(r['id'], r['level']) for r in rows]
            if len(set(pairs)) != len(pairs):
                raise ValueError('Ambiguous constants chart')
            return dict(zip(pairs, rows))
        old, new = index(legacy), index(current_config)
        common = old.keys() & new.keys()
        def calc(cfg):
            return _compute_results_from_userdata_records(
                records, cfg, build_const_table(cfg['const_table']['const_to_score']),
                collapse_duplicate_versions=False, duplicate_groups=duplicate_groups,
                default_ids=default_ids)
        old_results, new_results = calc(legacy), calc(current_config)
        if not old_results or not new_results:
            return failure
        old_rating = aggregate_topN_value(old_results, 'AI_rating', 20)
        new_rating = aggregate_topN_value(new_results, 'AI_rating', 20)
        # Structural verification is required for the local candidate; its
        # relation to the producer stays estimated in every returned field.
        if not all(_number(v) for v in (old_rating, new_rating, snapshot.rating_center)):
            return failure
        mapped = map_rating_query(old_rating, snapshot, constants_equivalent=True)
        if not mapped['queryEligible']:
            mapped.update(constantsEquivalent=False, estimated=True)
            return mapped
        old_ai = {(r.song_id, r.level): r.AI_rating for r in old_results}
        new_ai = {(r.song_id, r.level): r.AI_rating for r in new_results}
        deltas = [new_ai[k]-old_ai[k] for k in old_ai.keys() & new_ai.keys()]
        mapped.update(status='estimated_coordinate', queryMatched=False,
                      estimated=True, constantsEquivalent=False, botRating=new_rating,
                      legacyQueryRating=old_rating, agentRatingCenter=snapshot.rating_center,
                      coordinateDifference=new_rating-old_rating,
                      evidenceUse='estimated-legacy-coordinate-source-reference',
                      reasonCodes=['legacy_input_provenance_estimated'],
                      legacyConfigSha256=digest, legacyManifestVerified=True,
                      legacyManifestSha256=hashlib.sha256(json.dumps(legacy_manifest, sort_keys=True,
                          separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest(),
                      currentConfigSha256=hashlib.sha256(json.dumps(current_config, sort_keys=True,
                          separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest(),
                      inputRecordsSha256=hashlib.sha256(json.dumps(records, sort_keys=True,
                          separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest(),
                      legacyCenterReproduced=abs(old_rating-snapshot.rating_center) <= 1e-9,
                      producerConstantsBindingVerified=False, sourceReference=source_reference,
                      constantComparison=dict(
                          commonCharts=len(common), addedCharts=len(new.keys()-old.keys()),
                          removedCharts=len(old.keys()-new.keys()),
                          changedScoreConstants=sum(old[k]['score'] != new[k]['score'] for k in common),
                          changedNoteCounts=sum(old[k]['combo'] != new[k]['combo'] for k in common),
                          conversionTableEqual=legacy['const_table'] == current_config['const_table']),
                      personalReplay=dict(oldRatedCharts=len(old_results), newRatedCharts=len(new_results),
                                          pairedRatedCharts=len(deltas),
                                          observedPerChartRatingDeltaRange=[min(deltas), max(deltas)] if deltas else None,
                                          rangeScope='this authorized input only; not a population bound'))
        mapped['limitations'] += [
            'Manifest verifies the local legacy file, not its membership in the Agent export.',
            'Matching the exported center supports the candidate but is not a cryptographic input binding.',
            'Peer ratings and kernel weights are unchanged; no peer raw records were consumed.',
            'Coordinate conversion is recomputed per personal input, not a transferable scalar offset.']
        return mapped
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return failure


def validate_estimated_coordinate_mapping(mapping, snapshot):
    """Validate a local replay result; not a signature or producer-input proof."""
    if not isinstance(mapping, dict):
        return False
    hashes = ('legacyConfigSha256', 'currentConfigSha256', 'inputRecordsSha256', 'legacyManifestSha256')
    return (mapping.get('version') == VERSION and mapping.get('status') == 'estimated_coordinate'
            and all(mapping.get(k) is True for k in ('queryEligible', 'estimated', 'formulaEquivalent',
                                                    'legacyManifestVerified', 'legacyCenterReproduced'))
            and mapping.get('producerConstantsBindingVerified') is False
            and mapping.get('constantsEquivalent') is False and mapping.get('queryMatched') is False
            and mapping.get('artifactSha256') == snapshot.sha256 and snapshot.package_hashes_verified
            and snapshot.bandwidth == 1.0
            and all(isinstance(mapping.get(k), str) and re.fullmatch('[0-9a-f]{64}', mapping[k]) for k in hashes)
            and _number(mapping.get('legacyQueryRating')) and _number(mapping.get('botRating'))
            and mapping.get('agentRatingCenter') == snapshot.rating_center
            and abs(mapping['legacyQueryRating'] - snapshot.rating_center) <= 1e-9)
