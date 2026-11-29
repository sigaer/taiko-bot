"""Independent, fail-closed cohort evidence; never a personal score predictor.

The legacy adapters own decoding and reliability gates. A separately reviewed,
content-bound semantic contract is required before exposing their quantiles.
No production contract provider is registered by this module.
"""
from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
from math import isfinite

from .agent_cohort import AgentSnapshot
from .cohort import CohortArtifact, RATING_DEFINITION, SCORE_DEFINITION


@dataclass(frozen=True)
class CohortContract:
    artifact_fingerprint: str
    canonical_chart_id: str
    catalog_revision: str
    chart_revision: str
    source_hash: str
    snapshot_revision: str
    rating_definition: str
    score_definition: str
    # These are reviewed export semantics, not producer capability flags.
    observation_unit: str
    duplicate_policy: str
    missing_policy: str
    rating_match: str
    coverage_definition: str
    observed_from: str
    observed_to: str
    published_at: str
    valid_until: str
    verification_ref: str
    rating_formula_ref: str
    source_semantics_ref: str


def artifact_fingerprint(artifact):
    """Bind the semantic sidecar to all parsed aggregate content, including rows."""
    if not isinstance(artifact, CohortArtifact):
        return None
    raw = json.dumps(asdict(artifact), sort_keys=True, separators=(',', ':'),
                     allow_nan=False).encode()
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _date(value):
    try:
        value = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        return value if value.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _position(score, ref):
    if not _number(score):
        return dict(status='unavailable', reasonCodes=['score_missing'], band=None)
    if score < ref.q25:
        band = 'below_q25'
    elif score > ref.q75:
        band = 'above_q75'
    elif score < ref.q50:
        band = 'q25_to_q50'
    elif score > ref.q50:
        band = 'q50_to_q75'
    else:
        band = 'at_q50'
    return dict(status='available', score=score, band=band,
                # Quartiles do not identify an exact rank, especially with ties.
                percentile=None, successProbability=None)


def evaluate_cohort(row, *, artifact=None, binding=None, rating_position=None,
                    catalog_revision='', as_of=None, contract=None):
    """A: PB-score distribution conditional on Rating; B is independently unknown.

    row uses existing M0 song_id/level/score/target_score fields, plus exact
    canonicalChartId/chartRevision/sourceHash when evidence is requested.
    An available reference alone neither validates nor changes the personal goal.
    Caller-owned row, Binding and artifact are never mutated.
    """
    result = dict(status='unavailable', reasonCodes=[], distribution=None,
                  currentPosition=None, targetPosition=None, evidence=None,
                  effectiveModel='M0',
                  inverse=dict(status='unavailable',
                               question='rating_distribution_given_target_attainment',
                               reasonCodes=['independent_joint_rating_score_artifact_missing']))

    def unavailable(*reasons):
        result['reasonCodes'] = list(dict.fromkeys(reasons))
        return result

    if artifact is None:
        return unavailable('cohort_artifact_missing')
    if isinstance(artifact, AgentSnapshot):
        # A successful checksum is not a chart/Rating/observation contract.
        return unavailable(*artifact.blockers)
    if not isinstance(artifact, CohortArtifact):
        return unavailable('unsupported_cohort_artifact')
    if binding is None or not isinstance(contract, CohortContract):
        return unavailable('verified_semantic_contract_missing')
    if not isinstance(row, dict):
        return unavailable('chart_identity_unverified')
    canonical = artifact.canonical(row.get('song_id'), row.get('level'))
    if not canonical or row.get('canonicalChartId') != canonical:
        return unavailable('chart_identity_unverified')
    pairs = (
        ('canonical_chart_id', canonical), ('catalog_revision', catalog_revision),
        ('chart_revision', row.get('chartRevision')), ('source_hash', row.get('sourceHash')),
        ('rating_definition', RATING_DEFINITION), ('score_definition', SCORE_DEFINITION),
    )
    reasons = [name + '_mismatch' for name, expected in pairs
               if not expected or getattr(binding, name, None) != expected
               or getattr(contract, name, None) != expected]
    if artifact.catalog_revision != catalog_revision:
        reasons.append('catalog_revision_mismatch')
    if contract.artifact_fingerprint != artifact_fingerprint(artifact):
        reasons.append('aggregate_content_mismatch')
    if (not contract.verification_ref or contract.verification_ref != getattr(binding, 'verification_ref', None)
            or not contract.rating_formula_ref or not contract.source_semantics_ref):
        reasons.append('semantic_provenance_missing')
    semantics = {
        'observation_unit': 'distinct-player-chart-personal-best',
        'duplicate_policy': 'one-personal-best-per-distinct-player-chart',
        'missing_policy': 'absent-is-unknown-excluded-not-zero',
        'rating_match': 'explicit-rating-interval',
        'coverage_definition': 'observed-distinct-players/eligible-matched-distinct-players',
    }
    reasons += [key + '_unverified' for key, expected in semantics.items()
                if getattr(contract, key) != expected]
    dates = [_date(v) for v in (contract.observed_from, contract.observed_to,
                              contract.published_at, as_of, contract.valid_until)]
    if any(v is None for v in dates):
        reasons.append('observation_window_or_timezone_unverified')
    elif dates != sorted(dates):
        reasons.append('observation_window_stale_or_inconsistent')
    if not _number(rating_position):
        reasons.append('rating_position_missing')
    if reasons:
        return unavailable(*reasons)
    # Keep legacy selection/reliability behavior; do not relax it for R1.2.
    candidates = [r for r in artifact.rows if r.canonical_chart_id == canonical
                  and r.rating_definition == RATING_DEFINITION
                  and r.low <= rating_position < r.high]
    if len(candidates) != 1:
        return unavailable('matched_cohort_missing_or_ambiguous')
    ref = candidates[0]
    if (ref.snapshot_revision != contract.snapshot_revision
            or ref.snapshot_revision != getattr(binding, 'snapshot_revision', None)):
        return unavailable('snapshot_revision_mismatch')
    if not ref.reliable:
        return unavailable('insufficient_samples_coverage_or_uncertainty')
    verified = artifact.lookup(canonical, RATING_DEFINITION, rating_position,
                               catalog_revision=catalog_revision, score_definition=SCORE_DEFINITION)
    if verified != ref:
        return unavailable('aggregate_definition_mismatch')
    result.update(status='available', distribution=ref.reference(), effectiveModel=None,
                  currentPosition=_position(row.get('score'), ref),
                  targetPosition=_position(row.get('target_score'), ref),
                  evidence=dict(question='score_distribution_given_rating',
                      observationUnit=contract.observation_unit,
                      coverageDefinition=contract.coverage_definition,
                      observationWindow=[contract.observed_from, contract.observed_to],
                      publishedAt=contract.published_at, validUntil=contract.valid_until,
                      verificationRef=contract.verification_ref,
                      artifactFingerprint=contract.artifact_fingerprint,
                      confidence='passed_provisional_aggregate_gates',
                      interpretation='cross-sectional-personal-best-reference-only',
                      personalSuccessProbability=None, nextPlayPrediction=None,
                      targetAssessment='not_determined_by_cohort_alone'))
    return result
