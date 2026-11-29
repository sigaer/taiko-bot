"""Independent, evidence-bound R1.3 training matching (experimental policy).

Structural workload is a proxy for stimulus, not a prediction of physical gain.
An observed PB, crown or Rating ceiling cannot establish technical competence.
All replacement actions still pass the unchanged type-specific B4 evaluator.
This module performs no I/O and never modifies a player profile or input object.
"""
from datetime import datetime, timedelta
from math import isfinite
from statistics import median

from .actionability import evaluate


VERSION = 'bot-r1.3-training-match/1'
POLICY = 'bot-r1.3-structural-relative-workload/1'
SCOPE_KEYS = ('canonicalChartId', 'chartRevision', 'sourceHash',
              'catalogRevision', 'scoreRevision')
CHART_KEYS = SCOPE_KEYS[:3]
PLAYER_KEYS = ('catalogRevision', 'scoreRevision')
# These are reviewable experimental bands, not empirically calibrated success or
# improvement probabilities. Unknown dimensions intentionally have no proxy.
MIN_REFERENCES = 2
MIN_STIMULUS_RATIO = .9
MAX_LOAD_RATIO = 1.2
MAX_EVIDENCE_AGE = timedelta(days=30)
METRICS = {
    'stamina': ('sustained_load', ('longestSeconds',), 'sustained-bar-load-duration'),
    'speed': ('local_density', ('maxBarNotesPerSecond',), 'bar-average-note-density'),
    'complex': ('grid_runs', ('16', 'longestMixedRun'), 'within-bar-sixteenth-mixed-run-length'),
}
METRIC_COVERAGE = {
    'stamina': 'all-selected-course-supported-timing',
    'speed': 'all-selected-course-supported-timing',
    'complex': 'all-selected-bars-small-notes',
}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _same_scope(expected, actual, keys=SCOPE_KEYS):
    actual = _mapping(actual)
    return all(isinstance(expected.get(k), str) and expected[k]
               and expected[k] == actual.get(k) for k in keys)


def _time(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00')) if isinstance(value, str) else value
        return result if isinstance(result, datetime) and result.utcoffset() is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def _signal(status, reason, refs=(), **details):
    return dict(status=status, reasonCodes=[reason], evidenceRefs=list(refs), **details)


def _valid_evidence(value, scope, as_of, *, dimension=None):
    item = _mapping(value)
    known = _time(item.get('knownAt'))
    return (bool(item) and _same_scope(scope, item.get('scope'))
            and isinstance(item.get('evidenceRef'), str) and bool(item['evidenceRef'])
            and known is not None and known <= as_of and as_of - known <= MAX_EVIDENCE_AGE
            and (dimension is None or item.get('targetDimension') == dimension))


def _fresh_observation(item, as_of):
    key = 'occurredAt' if item.get('sourceKind') == 'verified_attempt' else 'assessedAt'
    observed, known = _time(item.get(key)), _time(item.get('knownAt'))
    return (observed is not None and known is not None and observed <= known <= as_of
            and as_of - observed <= MAX_EVIDENCE_AGE)


def _feature_metric(features, scope, dimension):
    """Accept only a bound metric produced by the registered R1.3 extractor."""
    from .technical_features_r13 import VERSION as EXTRACTOR_VERSION
    features = _mapping(features)
    if (not isinstance(dimension, str) or dimension not in METRICS or features.get('status') != 'available'
            or features.get('extractorVersion') != EXTRACTOR_VERSION
            or not _same_scope(scope, features.get('binding'), CHART_KEYS)):
        return None
    name, path, _ = METRICS[dimension]
    feature = _mapping(_mapping(features.get('features')).get(name))
    # Extractor metrics carry their own complete provenance; a top-level binding
    # alone cannot rescue a mixed-revision feature payload.
    if (feature.get('status') != 'available'
            or not _same_scope(scope, feature, CHART_KEYS)
            or feature.get('extractorVersion') != EXTRACTOR_VERSION
            or feature.get('coverage') != METRIC_COVERAGE[dimension]
            or not isinstance(feature.get('limitations'), list)):
        return None
    value = feature.get('value')
    for key in path:
        value = _mapping(value).get(key)
    if not _number(value) or value <= 0:
        return None
    return dict(value=value, feature=name, metric='.'.join(path),
                evidenceRef='tja:' + scope['sourceHash'] + ':' + scope['chartRevision'],
                coverage=feature['coverage'], limitations=list(feature['limitations']))


def _references(player, scope, dimension, as_of):
    result, seen, seen_sources = [], set(), set()
    rows = player.get('referenceCharts')
    if not isinstance(rows, list):
        return result
    # A bounded adapter cannot become an accidental full-library evaluator.
    for row in rows[:64]:
        row = _mapping(row)
        reference_scope = _mapping(row.get('scope'))
        chart_id = reference_scope.get('canonicalChartId')
        source_key = (reference_scope.get('sourceHash'), reference_scope.get('chartRevision'))
        if (not _same_scope(scope, reference_scope, PLAYER_KEYS)
                or not isinstance(chart_id, str) or not chart_id or chart_id in seen
                or chart_id == scope.get('canonicalChartId')
                or any(not isinstance(part, str) or not part for part in source_key)
                or source_key in seen_sources
                or source_key == (scope.get('sourceHash'), scope.get('chartRevision'))):
            continue
        competence = _mapping(row.get('competency'))
        if (not _valid_evidence(competence, reference_scope, as_of, dimension=dimension)
                or not _fresh_observation(competence, as_of)
                or competence.get('status') != 'demonstrated'
                or competence.get('sourceKind') not in ('verified_attempt', 'explicit_technical_assessment')):
            continue
        metric = _feature_metric(row.get('technicalFeatures'), reference_scope, dimension)
        if metric is None:
            continue
        seen.add(chart_id)
        seen_sources.add(source_key)
        result.append(dict(metric, competencyRef=competence['evidenceRef']))
    return result


def _actionability(candidate, scope, dimension, as_of):
    action = _mapping(candidate.get('action'))
    evidence = _mapping(candidate.get('evidence'))
    if (not _same_scope(scope, action)
            or action.get('intent') != 'dimension_training'
            or action.get('subtype') != 'dimension_practice'
            or _mapping(action.get('target')).get('dimension') != dimension):
        return dict(readiness='not_actionable', reasonCodes=['DEDICATED_ACTION_SCOPE_MISSING'], evidenceRefs=[])
    try:
        return evaluate(action, evidence, as_of=as_of)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return dict(readiness='not_actionable', reasonCodes=['DEDICATED_ACTION_EVIDENCE_INVALID'], evidenceRefs=[])


def evaluate_training_match(candidate: dict, *, target_dimension: str,
                            player_evidence: dict, as_of: datetime) -> dict:
    """Evaluate independent stimulus, relevance and fit without a combined score.

    candidate contains scope (SCOPE_KEYS), technicalFeatures, and action/evidence
    for the existing dimension-training evaluator. player_evidence.scope binds
    catalogRevision/scoreRevision. referenceCharts require distinct chart scopes,
    technicalFeatures and dated competency evidence (targetDimension, status,
    sourceKind, evidenceRef, occurredAt for verified attempts or assessedAt for
    explicit assessments, plus knownAt). prerequisites is an exact candidate-
    scoped explicit technical assessment with assessedAt/knownAt. Observation
    and knowledge must both be within 30 days. Optional ratingGrowth has the
    same binding, knownAt and sourceKind='existing_v1_analytic_ceiling'.

    Missing or stale evidence abstains. Explicit assumptions and numerical bands
    are returned so the experiment can be reviewed without implying validation.
    Ready-Now is exclusively the unchanged registered action evaluator's output.
    """
    now = _time(as_of)
    if now is None:
        raise ValueError('as_of must be timezone-aware')
    candidate, player = _mapping(candidate), _mapping(player_evidence)
    scope = _mapping(candidate.get('scope'))
    stimulus = _signal('unknown', 'INDEPENDENT_REFERENCE_WORKLOAD_MISSING')
    relevance = _signal('unknown', 'TRAINING_DIMENSION_STRUCTURE_UNKNOWN')
    fit = _signal('unknown', 'DIFFICULTY_FIT_EVIDENCE_MISSING')
    growth = _signal('unknown', 'RATING_GROWTH_EVIDENCE_MISSING')
    physical = _signal('unknown', 'PHYSICAL_TECHNICAL_GAIN_NOT_ESTIMATED')
    prerequisites = _signal('unknown', 'TECHNICAL_PREREQUISITES_UNKNOWN')
    valid_scope = (_same_scope(scope, scope) and _same_scope(scope, player.get('scope'), PLAYER_KEYS)
                   and scope.get('targetDimension') == target_dimension)
    metric = _feature_metric(candidate.get('technicalFeatures'), scope, target_dimension) if valid_scope else None
    actionability = _actionability(candidate, scope, target_dimension, now) if valid_scope else dict(
        readiness='not_actionable', reasonCodes=['PLAYER_OR_CHART_SCOPE_UNVERIFIED'], evidenceRefs=[])
    if metric:
        relevance = _signal('supported', 'REGISTERED_STRUCTURAL_PROXY_PRESENT', [metric['evidenceRef']],
            proxy=METRICS[target_dimension][2], metric=metric['metric'], value=metric['value'],
            semantics='structural-relevance-only', limitations=metric['limitations'])
        references = _references(player, scope, target_dimension, now)
        if len(references) >= MIN_REFERENCES:
            reference_value = median(row['value'] for row in references)
            ratio = metric['value'] / reference_value
            refs = [metric['evidenceRef']] + [r[key] for r in references for key in ('evidenceRef', 'competencyRef')]
            stimulus = _signal('supported' if ratio >= MIN_STIMULUS_RATIO else 'limited',
                'COMPARABLE_STRUCTURAL_STIMULUS' if ratio >= MIN_STIMULUS_RATIO else 'BELOW_REFERENCE_WORKLOAD', refs,
                relativeWorkload=ratio, referenceMedian=reference_value, referenceCount=len(references),
                interpretation='workload-comparison-not-training-gain')
            if ratio > MAX_LOAD_RATIO:
                fit = _signal('blocked', 'STRUCTURAL_LOAD_ABOVE_EXPERIMENTAL_BOUND', refs,
                              relativeWorkload=ratio)
            elif actionability['readiness'] in ('ready_now', 'reasonable_stretch'):
                fit = _signal('supported', 'STRUCTURE_AND_DEDICATED_LOAD_FIT',
                    refs + actionability.get('evidenceRefs', []), relativeWorkload=ratio,
                    readiness=actionability['readiness'])
    pre = _mapping(player.get('prerequisites'))
    if (valid_scope and _valid_evidence(pre, scope, now, dimension=target_dimension)
            and _fresh_observation(pre, now)
            and pre.get('sourceKind') == 'explicit_technical_assessment'):
        if pre.get('status') == 'met':
            prerequisites = _signal('supported', 'SCOPED_TECHNICAL_PREREQUISITES_MET', [pre['evidenceRef']])
        elif pre.get('status') == 'mismatch':
            prerequisites = _signal('blocked', 'SCOPED_TECHNICAL_PREREQUISITES_MISMATCH', [pre['evidenceRef']])
    rating = _mapping(player.get('ratingGrowth'))
    ceiling, cutoff = rating.get('maximumAttainableValue'), rating.get('currentTop20Cutoff')
    if (valid_scope and _valid_evidence(rating, scope, now, dimension=target_dimension)
            and rating.get('sourceKind') == 'existing_v1_analytic_ceiling'
            and all(_number(v) and v >= 0 for v in (ceiling, cutoff))):
        growth = _signal('limited' if ceiling <= cutoff else 'possible',
            'RATING_DIMENSION_CEILING_SATURATED' if ceiling <= cutoff else 'ANALYTIC_RATING_HEADROOM',
            [rating['evidenceRef']], maximumAttainableValue=ceiling, currentTop20Cutoff=cutoff,
            interpretation='analytic-ceiling-not-attainment-prediction')
    signals = dict(skillStimulus=stimulus, technicalRelevance=relevance, difficultyFit=fit,
                   ratingGrowthPotential=growth, physicalTechnicalTrainingPotential=physical,
                   prerequisites=prerequisites)
    eligible = all(signals[k]['status'] == 'supported' for k in
                   ('skillStimulus', 'technicalRelevance', 'difficultyFit', 'prerequisites'))
    if eligible:
        physical = signals['physicalTechnicalTrainingPotential'] = _signal('possible',
            'STRUCTURAL_PRACTICE_OPPORTUNITY_NOT_VALIDATED_GAIN',
            list(dict.fromkeys(stimulus['evidenceRefs'] + prerequisites['evidenceRefs'])))
    return dict(version=VERSION, policyVersion=POLICY, targetDimension=target_dimension, **signals,
        eligibleReplacement=eligible, actionability=actionability,
        reasonCodes=list(dict.fromkeys(code for signal in signals.values() for code in signal['reasonCodes'])),
        evidenceRefs=list(dict.fromkeys(ref for signal in signals.values() for ref in signal['evidenceRefs'])),
        experimentalPolicy=dict(minReferenceCharts=MIN_REFERENCES, minStimulusRatio=MIN_STIMULUS_RATIO,
                                maxLoadRatio=MAX_LOAD_RATIO, validated=False),
        limitations=['STRUCTURAL_PROXY_NOT_HAND_TECHNIQUE', 'TRAINING_GAIN_NOT_PREDICTED',
                     'PB_OR_CROWN_NOT_COMPETENCY', 'RATING_CEILING_NOT_PHYSICAL_GAIN',
                     'EXPERIMENTAL_BANDS_REQUIRE_PROSPECTIVE_REVIEW'])
