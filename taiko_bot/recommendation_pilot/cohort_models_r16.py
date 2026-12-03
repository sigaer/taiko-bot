"""R1.6 ordered quality signals, full-pool composition and personal daily steps.

No weighted recommendation score is fitted here. Quantiles only locate PBs and
goals in the exported group. Existing technical vetoes and B4 remain separate.
"""
from copy import deepcopy
from datetime import datetime

from .actionability import compose_priority
from .cohort_models_r14 import canonical, _number, _reference
from .cohort_models_r15 import _pool, _technical, _deprioritized, _crown, _changed
from .composition_r16 import compose_candidates
from .target_context_r16 import assess_target

VERSION = 'bot-r1.6-models/1'
QUALITY_POLICY = 'experimental-fit-gap-reference-span-lexicographic/1'
LARGE_GAP_FRACTION = .10


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _fit(row, technical):
    match = _mapping(_technical(row, technical).get('sixDimensionMatch'))
    if (match.get('status') == 'available'
            and match.get('version') == 'bot-r1.3-six-dimension/1'
            and match.get('band') in ('matched', 'lighter', 'bounded-gap', 'over-demand')):
        distance = _mapping(match.get('targetAxis')).get('distanceFromReference')
        return dict(band=match['band'], source='r13-normalized-demand-capacity',
                    distance=distance if _number(distance) and distance >= 0 else None)
    strict = row.get('is_in_strict_range')
    return dict(band='matched' if strict is True else 'loose' if strict is False else 'unknown',
                source='m0-existing-strict-interval' if type(strict) is bool else 'unknown', distance=None)


def _quality(row, context, technical, *, model):
    fit = _fit(row, technical)
    # The same group band can contain a small personal step or a very large
    # jump. A source-IQR crossing is a caution only when accompanied by a real
    # positive PB gap. It never establishes personal inability.
    relative = context['relativeGap']
    span = (context['status'] == 'reference_only'
            and context['currentPosition']['band'] == 'below_q25'
            and context['targetPosition']['band'] == 'above_q75'
            and _number(context['gapIqr']) and context['gapIqr'] > 1
            and _number(relative) and relative >= LARGE_GAP_FRACTION)
    large = (context['status'] == 'reference_only'
             and _number(relative) and relative >= LARGE_GAP_FRACTION)
    tier = {'matched':0, 'lighter':1, 'bounded-gap':1, 'unknown':1,
            'loose':2, 'over-demand':3}[fit['band']]
    reasons, eligible = [], True
    if fit['band'] == 'over-demand':
        eligible = False
        reasons.append('EXISTING_NORMALIZED_MATCH_OVER_DEMAND')
    if span or large:
        tier = max(tier, 2)
        reasons.append('LARGE_PERSONAL_GAP_WITH_GROUP_CONTEXT')
    if span:
        reasons.append('CROSSES_SOURCE_IQR_NOT_PERSONAL_IMPOSSIBILITY')
    if context['personalAssessment'] == 'too_high':
        reasons.append('ORIGINAL_TARGET_NOT_SUPPORTED_BY_PERSONAL_EVIDENCE')
        if model == 'M3' and context['calibration']:
            reasons.append('SEPARATE_B4_DAILY_ACTION_AVAILABLE')
        else:
            eligible = False
    if context['personalAssessment'] == 'too_low':
        reasons.append('ORIGINAL_STEP_SMALL_RELATIVE_TO_PERSONAL_STABLE')
        if model == 'M1':
            # A tiny gap is not automatically the most worthwhile goal when
            # independent personal evidence supports substantially more room.
            tier = max(tier, 2)
    if model == 'M3' and _deprioritized(row):
        tier = max(tier, 3)
        reasons.append('R13_DEPRIORITIZATION_RETAINED')
    return dict(policy=QUALITY_POLICY, tier=tier, eligible=eligible, reasons=reasons,
        signals=dict(sixDimensionFit=fit, personalAssessment=context['personalAssessment'],
            relativeGap=relative, gapIqr=context['gapIqr'], crossesReferenceSpan=span,
            currentPosition=context['currentPosition'], targetPosition=context['targetPosition']),
        semantics='ordered-experimental-cautions-not-success-or-training-estimates')


def _rank(row, index):
    quality = row['qualityR16']; signals = quality['signals']; fit = signals['sixDimensionFit']
    # Coarse bins make insignificant numerical changes stable. Unknown PB or
    # absent targets have no invented gap. Existing mode/played scopes are
    # retained by the caller, and no low-PB-only boost exists.
    distance = fit['distance']
    gap = signals['relativeGap']
    gap_bin = int(max(0, gap) / .01) if _number(gap) else 0
    return (not quality['eligible'], quality['tier'],
            int(distance / .05) if _number(distance) else 0, gap_bin,
            int(signals['crossesReferenceSpan']), index)


def _personal_source(row, originals):
    # _pool adds discovery annotations; R1.3 adds evidence. Reuse the exact
    # original action only if every original field still has the same value.
    original = originals.get(canonical(row))
    return original if original is not None and all(row.get(k) == v for k,v in original.items()) else row


def _priority_action(row, context, personal, *, model):
    if model in ('M2', 'M3') and context.get('calibration'):
        calibration = context['calibration']
        return dict(deepcopy(row), target_score=calibration['suggestedTargetScore'],
            originalTargetScore=row.get('target_score'), actionRole='separate_daily_calibration',
            action=deepcopy(calibration['action']), actionability=deepcopy(calibration['actionability']),
            familyId=calibration.get('familyId'))
    if context.get('personalEvidenceStatus') == 'available':
        return dict(deepcopy(row), action=deepcopy(personal['action']),
            actionability=deepcopy(context['originalActionability']), familyId=personal.get('familyId'))
    return deepcopy(row)


def run_models_r16(rows, *, candidate_pool=(), r13_rows=None, evidence_by_chart=None,
                   technical_by_chart=None, personal_by_chart=None, metadata_by_chart=None,
                   as_of, limit=20):
    if not isinstance(as_of, datetime) or as_of.tzinfo is None:
        raise ValueError('Timezone-aware comparison time required')
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError('Display limit must be between 0 and 20')
    baseline, candidates = deepcopy(list(rows)), deepcopy(list(candidate_pool))
    r13 = deepcopy(baseline if r13_rows is None else list(r13_rows))
    evidence_by_chart, technical_by_chart = evidence_by_chart or {}, technical_by_chart or {}
    personal_by_chart = personal_by_chart or {}
    originals = {canonical(r):r for r in candidates}
    originals.update({canonical(r):r for r in baseline})
    vetoed = {canonical(r) for r in baseline} - {canonical(r) for r in r13}
    models, evaluated, audit = dict(M0=deepcopy(baseline), R13=deepcopy(r13)), {}, {}
    for name in ('M1', 'M2', 'M3'):
        output, details = _pool(r13 if name == 'M3' else baseline, candidates,
            blocked=vetoed if name == 'M3' else (), technical=technical_by_chart, hybrid=name == 'M3')
        before = [canonical(r) for r in output]
        consulted, participating, assessed, groups, calibrations = [], [], [], {}, []
        for index, row in enumerate(output):
            chart = canonical(row); personal = personal_by_chart.get(chart)
            source = _personal_source(row, originals)
            evidence = evidence_by_chart.get(chart)
            context = assess_target(source, evidence, personal, as_of=as_of)
            row['targetContextR16'] = context
            row['qualityR16'] = _quality(row, context, technical_by_chart, model=name)
            ref = None if _crown(row) else _reference(row, evidence, 'targetCalibration' if name == 'M2' else 'ranking')
            if ref:
                row['cohortR16'] = deepcopy(evidence)
                consulted.append(chart)
                has_target = context['targetPosition']['status'] == 'reference_only'
                if has_target:
                    assessed.append(chart)
                if has_target or (name != 'M2' and context['currentPosition']['status'] == 'reference_only'):
                    participating.append(chart)
                    # Never compare unplayed records as zero-score PBs or use
                    # ordinary quantiles to order crown actions.
                    group = (row.get('is_unplayed'), row.get('target_key'))
                    groups.setdefault(group, []).append(index)
            if name in ('M2', 'M3') and context['calibration']:
                calibrations.append(_priority_action(row, context, personal, model=name))
        if name != 'M2':
            # Missing Cohort keeps its ranking slot; independent quality gates
            # and diversity may still affect final composition transparently.
            for indices in groups.values():
                ordered = [output[i] for i in sorted(indices, key=lambda i: _rank(output[i], i))]
                for i,row in zip(indices, ordered):
                    output[i] = row
            composed = compose_candidates(output, limit=limit, metadata_by_chart=metadata_by_chart)
            selected, composition = composed['rows'], composed['audit']
        else:
            # M2 isolates target assessment/calibration from ranking changes.
            selected, composition = deepcopy(output[:limit]), None
        models[name], evaluated[name] = selected, deepcopy(output)
        selected_charts = {canonical(r) for r in selected}
        priority_inputs = [_priority_action(r, r['targetContextR16'], personal_by_chart.get(canonical(r)), model=name)
                          for r in selected]
        # Technical veto/deprioritization cannot be undone by a score estimate.
        if name == 'M3':
            priority_inputs = [r for r in priority_inputs if not _deprioritized(r)]
        audit[name] = dict(**details, fullPoolCount=len(output), selectedCount=len(selected),
            composition=composition, evidenceConsultedCharts=consulted, participatingCharts=participating,
            targetAssessmentCharts=assessed,
            selectedEvidenceConsultedCharts=[c for c in consulted if c in selected_charts],
            selectedParticipatingCharts=[c for c in participating if c in selected_charts],
            selectedTargetAssessmentCharts=[c for c in assessed if c in selected_charts],
            nonCohortCharts=[c for c in before if c not in consulted],
            rankChanged=_changed(output, before), selectedRankChanged=_changed(selected, before[:limit]),
            targetsChanged=len(calibrations), originalTargetsChanged=0, calibrationActions=calibrations,
            selectedCalibrationActions=[r for r in calibrations if canonical(r) in selected_charts],
            qualityExcludedCharts=[canonical(r) for r in output if not r['qualityR16']['eligible']] if name != 'M2' else [],
            addedSelectedCharts=[canonical(r) for r in selected if canonical(r) not in {canonical(r) for r in baseline}],
            priority=compose_priority(priority_inputs, limit=limit),
            semantics='new-daily-actions-counted-separately-from-immutable-original-goals')
    return dict(version=VERSION, models=models, evaluatedModels=evaluated, audit=audit)
