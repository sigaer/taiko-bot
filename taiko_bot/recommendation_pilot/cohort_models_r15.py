"""R1.5 full-pool Cohort comparison; frozen M0/R1.3 and independent B4 gates.

Quantiles describe the selected source group. They supply ordered reference
signals, never personal predictions, new targets, or training competence.
"""
from copy import deepcopy
from datetime import datetime

from .actionability import compose_priority
from .cohort_models_r14 import canonical, _number, _reference

VERSION = 'bot-r1.5-models/1'
CROWNS = {'full_combo', 'dondaful', 'fc', 'df', 'clear'}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _crown(row):
    return (row.get('target_key') in CROWNS
            or _mapping(row.get('action')).get('intent') == 'crown_completion')


def _completed(row):
    if _crown(row):
        # PB is not crown evidence. Only explicit existing crown state counts.
        crown = _mapping(row.get('crown'))
        key = row.get('target_key')
        fc = crown.get('full_combo') is True or crown.get('dondaful_combo') is True
        df = crown.get('dondaful_combo') is True
        return ((key in ('full_combo', 'fc') and fc)
                or (key in ('dondaful', 'df') and df))
    pb, target = row.get('score'), row.get('target_score')
    return _number(pb) and _number(target) and target > 0 and pb >= target


def _position(value, ref):
    if not _number(value) or value < 0:
        return dict(status='unavailable', band='unknown')
    band = ('below_q25' if value < ref['q25'] else 'above_q75'
            if value > ref['q75'] else 'within_iqr')
    return dict(status='reference_only', score=value, band=band)


def _assessment(row, ref):
    pb = None if row.get('is_unplayed') is True else row.get('score')
    target = row.get('target_score')
    current, goal = _position(pb, ref), _position(target, ref)
    return dict(status='reference_only' if goal['status']=='reference_only' else 'numeric_target_missing',
                currentPB=pb, originalTargetScore=target, targetScore=target,
                q25=ref['q25'], q50=ref['q50'], q75=ref['q75'],
                currentPosition=current, targetPosition=goal, position=goal['band'],
                targetDeviation='above_reference_iqr' if goal['band']=='above_q75' else
                    'below_reference_iqr' if goal['band']=='below_q25' else
                    'within_reference_iqr' if goal['band']=='within_iqr' else 'unknown',
                personalReachability='unknown', successProbability=None,
                ratingDistance=ref.get('ratingDistance'),
                semantics='conditional-group-pb-reference-not-personal-next-play-forecast')


def _technical(row, technical):
    return (_mapping(technical.get(canonical(row))) or
            _mapping(_mapping(row.get('adaptive')).get('training')))


def _technical_veto(row, technical):
    signals = _technical(row, technical)
    match = _mapping(signals.get('sixDimensionMatch'))
    return (match.get('status') == 'available' and match.get('band') == 'over-demand') or any(
               _mapping(signals.get(key)).get('status') in ('blocked', 'unsupported')
               for key in ('prerequisites', 'skillStimulus', 'technicalRelevance', 'difficultyFit'))


def _deprioritized(row):
    return _mapping(_mapping(row.get('refinement')).get('decision')).get('priority') == 'deprioritized'


def _pool(seed, candidates, *, blocked=(), technical=None, hybrid=False):
    output, seen, removed, duplicates, invalid = [], set(), [], [], 0
    seed_charts = {canonical(row) for row in seed}
    for original in [*seed, *candidates]:
        row = deepcopy(original)
        chart = canonical(row)
        if chart is None:
            invalid += 1
            continue
        if chart in seen:
            duplicates.append(chart)
            continue
        seen.add(chart)
        reason = ('R13_ORIGINAL_VETO' if chart in blocked else
                  'TARGET_ALREADY_ACHIEVED' if _completed(row) else
                  'EXPLICIT_TECHNICAL_VETO' if hybrid and _technical_veto(row, technical or {}) else None)
        if reason:
            removed.append(dict(canonicalChartId=chart, reason=reason))
            continue
        if chart not in seed_charts:
            signals = _technical(row, technical or {})
            known_technical = any(_mapping(signals.get(key)).get('status') in
                ('supported', 'unsupported', 'blocked') for key in
                ('prerequisites', 'skillStimulus', 'technicalRelevance', 'difficultyFit'))
            row['cohortDiscoveryR15'] = dict(role='ordinary_reference',
                independentTrainingReplacement=False,
                technicalEvidence='available' if known_technical else 'unknown')
        if hybrid:
            signals = _technical(row, technical or {})
            if signals:
                row['cohortTechnicalR15'] = deepcopy(signals)
            # Existing R1.3 decision is authoritative. Cohort never upgrades it.
            if _deprioritized(row) or (chart not in seed_charts and
                    _mapping(row.get('action')).get('intent') == 'dimension_training' and
                    not all(_mapping(signals.get(k)).get('status') == 'supported' for k in
                            ('prerequisites', 'skillStimulus', 'technicalRelevance', 'difficultyFit'))):
                if isinstance(row.get('actionability'), dict):
                    row['actionability']['readiness'] = 'not_actionable'
        output.append(row)
    if hybrid:
        output.sort(key=_deprioritized)
    return output, dict(removed=removed, duplicateCharts=duplicates, invalidIdentityCount=invalid)


def _changed(rows, before):
    return sum(canonical(row) != chart for row, chart in zip(rows, before))


def run_models_r15(rows, *, candidate_pool=(), r13_rows=None, evidence_by_chart=None,
                   technical_by_chart=None, as_of, limit=20):
    """Evaluate complete upstream pools before pagination, without changing M0.

    Unknown Cohort rows retain their slots inside the existing strict/unplayed/
    target scopes. Hybrid exclusions remain independent of Cohort availability.
    Caller supplies existing generator results, not an arbitrary catalog scan.
    """
    if not isinstance(as_of, datetime) or as_of.tzinfo is None:
        raise ValueError('Timezone-aware comparison time required')
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError('Display limit must be between 0 and 20')
    baseline = deepcopy(list(rows))
    candidates = deepcopy(list(candidate_pool))
    r13 = deepcopy(baseline if r13_rows is None else list(r13_rows))
    evidence_by_chart = evidence_by_chart or {}
    technical_by_chart = technical_by_chart or {}
    models = dict(M0=deepcopy(baseline), R13=deepcopy(r13))
    evaluated, audit = {}, {}
    original_charts = {canonical(row) for row in baseline}
    vetoed = original_charts - {canonical(row) for row in r13}
    for name in ('M1', 'M2', 'M3'):
        output, details = _pool(r13 if name=='M3' else baseline, candidates,
            blocked=vetoed if name=='M3' else (), technical=technical_by_chart, hybrid=name=='M3')
        before = [canonical(row) for row in output]
        participating, assessed, consulted, groups = [], [], [], {}
        for index, row in enumerate(output):
            if _crown(row):
                continue
            chart = canonical(row)
            evidence = evidence_by_chart.get(chart)
            ref = _reference(row, evidence, 'targetCalibration' if name=='M2' else 'ranking')
            if ref is None:
                continue
            assessment = _assessment(row, ref)
            row['cohortR15'] = deepcopy(evidence)
            row['cohortTargetAssessment'] = assessment
            consulted.append(chart)
            has_target = assessment['targetPosition']['status']=='reference_only'
            has_pb = assessment['currentPosition']['status']=='reference_only'
            if has_target:
                assessed.append(chart)
            comparable = has_target if name=='M2' else has_target or has_pb
            if comparable:
                participating.append(chart)
                if name!='M2':
                    group = (row.get('is_in_strict_range'), row.get('is_unplayed'),
                             row.get('target_key'), _deprioritized(row) if name=='M3' else False)
                    groups.setdefault(group, []).append(index)
        def rank(index):
            row = output[index]
            assessment = row['cohortTargetAssessment']
            # Lexicographic experiments, not a fitted score: first retain targets
            # within the source IQR; then prefer PB with source-reference headroom.
            # A low PB is a comparison opportunity, never an ability diagnosis.
            goal = {'within_iqr':0, 'below_q25':1, 'unknown':1, 'above_q75':2}
            pb = {'below_q25':0, 'within_iqr':1, 'unknown':1, 'above_q75':2}
            return (goal[assessment['targetPosition']['band']],
                    pb[assessment['currentPosition']['band']], index)
        for indices in groups.values():
            ordered = [output[index] for index in sorted(indices, key=rank)]
            for index, row in zip(indices, ordered):
                output[index] = row
        selected = deepcopy(output[:limit])
        models[name] = selected
        evaluated[name] = deepcopy(output)
        selected_charts = {canonical(row) for row in selected}
        audit[name] = dict(**details, fullPoolCount=len(output), selectedCount=len(selected),
            evidenceConsultedCharts=consulted, participatingCharts=participating,
            selectedEvidenceConsultedCharts=[c for c in consulted if c in selected_charts],
            selectedParticipatingCharts=[c for c in participating if c in selected_charts],
            targetAssessmentCharts=assessed,
            selectedTargetAssessmentCharts=[c for c in assessed if c in selected_charts],
            nonCohortCharts=[c for c in before if c not in consulted],
            selectedNonCohortCharts=[canonical(r) for r in selected if canonical(r) not in consulted],
            rankChanged=_changed(output, before), selectedRankChanged=_changed(selected, before[:limit]),
            targetsChanged=0, numericTargetsUnchanged=sum(_number(r.get('target_score')) for r in output),
            addedSelectedCharts=[canonical(r) for r in selected if canonical(r) not in original_charts],
            priority=compose_priority(selected, limit=limit),
            semantics='participation-is-comparison-not-quality-or-success')
    return dict(version=VERSION, models=models, evaluatedModels=evaluated, audit=audit)
