"""Independent R1.6 group context and evidence-bounded daily target experiment.

Quantile coordinates describe source PBs, not personal difficulty or probability.
The experimental small-step rule compares the original gap with one quarter of
the independently supported stable improvement. It is not a learned threshold.
"""
from copy import deepcopy

from .actionability import SCOPE_FIELDS, evaluate, target_hash
from .cohort_models_r14 import _number, _reference, canonical
from .cohort_models_r15 import _crown
from .review_adapter_r12 import digest

VERSION = 'bot-r1.6-target-context/1'
SMALL_STEP_FRACTION = .25
SMALL_STEP_POLICY = 'experimental-gap-below-quarter-stable-improvement/1'


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _position(value, ref):
    if ref is None or not _number(value) or value < 0:
        return dict(status='unavailable', band='unknown', medianOffset=None, iqrCoordinate=None)
    width = ref['q75'] - ref['q25']
    return dict(status='reference_only', score=value,
                band='below_q25' if value < ref['q25'] else 'above_q75'
                if value > ref['q75'] else 'within_iqr',
                medianOffset=value-ref['q50'],
                iqrCoordinate=(value-ref['q50'])/width if width > 0 else None)


def _personal(row, context, *, as_of):
    """Validate the unchanged binding, then probe the registered stable target.

    Probing avoids letting the original unsupported target conceal otherwise
    usable personal evidence. All identity, freshness, sample and model checks
    still run through the unchanged B4 evaluator.
    """
    unknown = dict(personalEvidenceStatus='unavailable', personalAssessment='unknown',
                   personalReasonCodes=[], goalLevel='unknown', calibration=None)
    if not isinstance(context, dict):
        return dict(unknown, personalReasonCodes=['PERSONAL_CONTEXT_MISSING'])
    if context.get('candidateSha256') != digest(row):
        return dict(unknown, personalReasonCodes=['CANDIDATE_BINDING_MISMATCH'])
    action, evidence = _mapping(context.get('action')), _mapping(context.get('evidence'))
    estimate = _mapping(evidence.get('estimate'))
    pb, target, stable = row.get('score'), row.get('target_score'), estimate.get('stableScore')
    if (action.get('intent') != 'score_improvement' or action.get('subtype') != 'score_target'
            or action.get('canonicalChartId') != canonical(row)
            or action.get('target_score') != target
            or estimate.get('currentBestScore') != pb
            or row.get('is_unplayed') is True
            or any(key in row and row[key] != action.get(key)
                   for key in (*SCOPE_FIELDS, 'chartRevision'))):
        return dict(unknown, personalReasonCodes=['PERSONAL_SCOPE_MISMATCH'])
    try:
        valid_hash = action.get('targetHash') == target_hash(action)
    except (ValueError, TypeError):
        valid_hash = False
    if not valid_hash:
        return dict(unknown, personalReasonCodes=['TARGET_BINDING_MISMATCH'])
    if not all(type(v) is int and v >= 0 for v in (pb, target, stable)):
        return dict(unknown, personalReasonCodes=['PERSONAL_NUMERIC_EVIDENCE_MISSING'])
    if target <= pb:
        return dict(unknown, personalReasonCodes=['TARGET_ALREADY_MET'])
    probe = deepcopy(action)
    probe['target_score'] = stable
    probe['targetHash'] = target_hash(probe)
    supported = evaluate(probe, evidence, as_of=as_of)
    if supported['readiness'] != 'ready_now':
        return dict(unknown, personalReasonCodes=supported['reasonCodes'])
    original = evaluate(action, evidence, as_of=as_of)
    reasons = set(original['reasonCodes'])
    too_high = (original['readiness'] == 'not_actionable'
                and reasons <= {'TARGET_UNSUPPORTED', 'SCORE_TARGET_INVALID'})
    # A positive daily step below stable is normally reasonable. Only a much
    # smaller step qualifies for this explicitly experimental low-target flag.
    too_low = (original['readiness'] == 'ready_now'
               and 0 < target-pb < SMALL_STEP_FRACTION*(stable-pb))
    if original['readiness'] == 'not_actionable' and not too_high:
        return dict(unknown, personalReasonCodes=original['reasonCodes'])
    assessment = 'too_high' if too_high else 'too_low' if too_low else 'reasonable'
    level = 'unsupported' if too_high else 'stretch' if original['readiness'] == 'reasonable_stretch' else 'daily'
    result = dict(personalEvidenceStatus='available', personalAssessment=assessment,
                  personalReasonCodes=original['reasonCodes'], goalLevel=level,
                  stableScore=stable, predictedPB=estimate.get('pbScore'),
                  personalAssessmentPolicy=SMALL_STEP_POLICY,
                  originalActionability=original, calibration=None)
    if too_high or too_low:
        # This is a separate suggested daily step, never an edit of Bot's goal.
        result['calibration'] = dict(originalTargetScore=target,
            suggestedTargetScore=stable, practiceGap=stable-pb,
            direction='lower' if stable < target else 'higher', goalLevel='daily',
            action=probe, actionability=supported, familyId=context.get('familyId'),
            semantics='registered-personal-stable-estimate-not-group-quantile-or-success-probability')
    return result


def assess_target(row, cohort=None, personal_context=None, *, as_of):
    """Return context without mutating the row, target, Cohort or personal input.

    The context hash binds the exact original candidate; callers must pass that
    candidate before adding model annotations. Cohort revisions do not gate a
    personal action, whose independent B4 scope remains authoritative.
    """
    pb = None if row.get('is_unplayed') is True else row.get('score')
    target = row.get('target_score')
    crown = _crown(row)
    ref = None if crown else _reference(row, cohort, 'targetCalibration')
    current, goal = _position(pb, ref), _position(None if crown else target, ref)
    gap = target-pb if not crown and all(_number(v) for v in (pb, target)) else None
    width = ref['q75']-ref['q25'] if ref else None
    result = dict(version=VERSION,
        status='reference_only' if ref else 'unavailable',
        currentPB=pb, originalTargetScore=target, targetScore=target,
        currentPosition=current, targetPosition=goal, position=goal['band'],
        signedGap=gap, relativeGap=gap/pb if gap is not None and pb > 0 else None,
        gapIqr=gap/width if gap is not None and width is not None and width > 0 else None,
        targetAchieved=gap is not None and gap <= 0,
        targetDeviation={'below_q25':'below_reference_iqr', 'above_q75':'above_reference_iqr',
                         'within_iqr':'within_reference_iqr'}.get(goal['band'], 'unknown'),
        personalReachability='unknown', successProbability=None,
        semantics='group-pb-location-not-personal-success-probability',
        q25=ref['q25'] if ref else None, q50=ref['q50'] if ref else None,
        q75=ref['q75'] if ref else None, iqr=width,
        ratingDistance=ref.get('ratingDistance') if ref else None)
    if crown:
        result.update(personalEvidenceStatus='unavailable', personalAssessment='unknown',
                      personalReasonCodes=['CROWN_REQUIRES_INDEPENDENT_EVALUATOR'],
                      goalLevel='unknown', calibration=None)
    else:
        result.update(_personal(row, personal_context, as_of=as_of))
    return result
