"""R1.2 case-scoped training evidence; no score prediction or technique guessing.

This module has no I/O. A caller must bind parsed charts to their canonical identity
and revision before extracting observations. Owner opinions apply only to an exact
review exposure, never to every player or to a new target on the same chart.
"""
from math import isfinite
import re


SCOPE_KEYS = ('canonicalChartId', 'caseId', 'exactReviewKey', 'scoreRevision',
              'catalogRevision')
STRUCTURE_KEYS = ('canonicalChartId', 'chartRevision', 'sourceHash')


def _signal(status, reason, refs=(), **details):
    return dict(status=status, reasonCodes=[reason], evidenceRefs=list(refs), **details)


def _same_scope(expected, actual, keys):
    return (isinstance(expected, dict) and isinstance(actual, dict)
            and all(isinstance(expected.get(k), str) and expected[k]
                    and expected[k] == actual.get(k) for k in keys))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def select_unbranched_section(text, course):
    """Bounded single-file adapter around Core, without changing its M0 parser.

    Remove TJA // comments before parsing (Core otherwise drops those bars),
    isolate one course so branches in another course cannot contaminate it, and
    preserve empty bars. Unsupported note alphabets/branching fail closed.
    """
    from sakura_taiko_core.parser.chart_analysis import parse_tja_multi, normalize_course_name
    lines=[line.split('//',1)[0].strip() for line in text.splitlines()]
    starts=[i for i,line in enumerate(lines) if re.match(r'^COURSE\s*:',line,re.I)]
    selected=[]
    for index,start in enumerate(starts):
        if normalize_course_name(lines[start].split(':',1)[1].strip())==course:
            selected.append(lines[start:starts[index+1] if index+1<len(starts) else len(lines)])
    if len(selected)!=1:
        raise ValueError('ambiguous_course')
    selected=selected[0]
    if any(re.match(r'^#(?:BRANCHSTART|START\s+P[12])',line,re.I) for line in selected):
        raise ValueError('branch_or_multiplayer_not_supported')
    if sum(line.upper()=='#START' for line in selected)!=1 or sum(line.upper()=='#END' for line in selected)!=1:
        raise ValueError('ambiguous_start_end')
    normalized=lines[:starts[0]];capturing=False;pending=''
    for line in selected:
        if line.upper()=='#START': capturing=True
        elif line.upper()=='#END':
            if pending: raise ValueError('unterminated_bar')
            capturing=False
        elif capturing and line and not line.startswith('#'):
            if not re.fullmatch(r'[0-9,]+',line): raise ValueError('unsupported_note_syntax')
            # Preserve empty measures and multiple comma-delimited bars.
            chunks=line.split(',')
            for part in chunks[:-1]:
                normalized.append((pending+part or '0')+',');pending=''
            pending+=chunks[-1]
            continue
        normalized.append(line)
    _,sections=parse_tja_multi('\n'.join(normalized))
    matches=[section for section in sections if section.course==course]
    if len(matches)!=1: raise ValueError('parsed_course_missing')
    return matches[0]


def observations_from_section(section, binding):
    """Describe one already selected Core ChartSection, without parsing a library.

    Reuses Core's exact-grid sampling. Runs are literal consecutive small red/blue
    notes; large notes and roll markers interrupt them. Bar indices are one-based.
    These are notation observations, not a hand-technique, timing, or difficulty
    classifier. The source parser does not retain branch or in-bar tempo changes;
    callers must attest a single unbranched selected course. No BPM inference occurs.
    """
    from sakura_taiko_core.parser.chart_analysis import extract_runs, sample_bar_by_basegrid

    if not _same_scope(binding, binding, STRUCTURE_KEYS):
        raise ValueError('Bound chart identity, chart revision and source hash required')
    if binding.get('singleUnbranchedCourseVerified') is not True:
        raise ValueError('Existing section parser needs verified unbranched course')
    if not section.bars:
        raise ValueError('Empty chart section')
    expected_course = binding.get('course')
    if not expected_course or section.course != expected_course:
        raise ValueError('Selected course must match binding')
    by_grid = {}
    for grid in (12, 16, 24):
        per_bar = []
        for index, bar in enumerate(section.bars, 1):
            if bar.measure_a <= 0 or bar.measure_b <= 0:
                raise ValueError('Invalid measure')
            tokens = sample_bar_by_basegrid(bar.raw_digits, bar.measure_a, bar.measure_b, grid)
            # A lone note can lie on many grids and is not evidence of that spacing.
            runs = [run for _, _, run in extract_runs(tokens) if len(run) >= 2]
            if runs:
                per_bar.append(dict(bar=index, runLengths=[len(r) for r in runs],
                    colorChanges=sum(sum(a != b for a, b in zip(r, r[1:])) for r in runs),
                    consecutiveNotes=sum(map(len, runs))))
        notes = sum(row['consecutiveNotes'] for row in per_bar)
        by_grid[str(grid)] = dict(bars=per_bar, barsWithRuns=len(per_bar),
            longestWithinBarRun=max((n for row in per_bar for n in row['runLengths']), default=0),
            largestBarShare=(max(row['consecutiveNotes'] for row in per_bar) / notes if notes else None))
    return dict(binding={k: binding[k] for k in STRUCTURE_KEYS},
                evidenceRef=binding.get('evidenceRef', 'tja:' + binding['sourceHash']),
                extractorVersion='bot-r1.2-core-strict-grid-v1',
                coverage='partial-small-notes-within-bars', course=section.course,
                barCount=len(section.bars), grids=by_grid,
                limitations=['no-hand-technique-inference', 'no-timing-or-speed-estimate',
                             'no-cross-bar-run-estimate', 'not-player-training-benefit'])


def evaluate_training(context):
    """Return independent signals from exact feedback and verified observations.

    Context: scope (SCOPE_KEYS), feedback with the same scope and evidenceRef,
    trainingDimension, currentPB/targetScore (optional), structure (optional output
    from observations_from_section), chartBinding (STRUCTURE_KEYS, optional).
    dimensionProgress optionally carries the same five-key scope, dimension,
    maximumAttainableValue, currentTop20Cutoff and evidenceRef. These values must
    come from the existing V1 analytic ceiling and observed dimension Top20.

    A suitable owner judgment is useful training evidence, but cannot satisfy
    technical prerequisites or establish personal success probability. Missing
    fields stay unknown. No general chart labels are learned from owner feedback.
    """
    training = _signal('unknown', 'TRAINING_EVIDENCE_MISSING')
    technical = _signal('unknown', 'TECHNICAL_PREREQUISITES_UNKNOWN')
    progress = _signal('unknown', 'PROGRESS_EVIDENCE_MISSING')
    scope = context.get('scope') or {}
    feedback = context.get('feedback') or {}
    valid_feedback = (_same_scope(scope, feedback.get('scope'), SCOPE_KEYS)
                      and isinstance(feedback.get('evidenceRef'), str)
                      and bool(feedback['evidenceRef']))
    if feedback and not valid_feedback:
        training = _signal('unknown', 'FEEDBACK_SCOPE_UNVERIFIED')
        technical = _signal('unknown', 'FEEDBACK_SCOPE_UNVERIFIED')
    if valid_feedback:
        refs = [feedback['evidenceRef']]
        tv = feedback.get('training_value') or {}
        mismatch = feedback.get('technical_mismatch') or {}
        if tv.get('value') == 'insufficient':
            training = _signal('blocked', 'OWNER_INSUFFICIENT_STIMULUS', refs,
                               evidenceScope='exact-review-case')
        elif tv.get('value') == 'suitable':
            training = _signal('supported', 'OWNER_TRAINING_VALUE_SUPPORTED', refs,
                               evidenceScope='exact-review-case')
        elif tv.get('value') == 'alternative_dimension':
            training = _signal('limited', 'OWNER_ALTERNATIVE_TRAINING_DIMENSION', refs,
                suggestedDimensions=list(tv.get('suggestedDimensions') or []),
                evidenceScope='exact-review-case')
        if mismatch.get('value') == 'prerequisite_missing':
            technical = _signal('blocked', 'OWNER_TECHNICAL_PREREQUISITE_MISSING', refs,
                                evidenceScope='exact-review-case')
        elif mismatch.get('value') == 'dimension_mismatch':
            technical = _signal('limited', 'OWNER_DIMENSION_MISMATCH', refs,
                                evidenceScope='exact-review-case')
            if training['status'] != 'blocked':
                if training['status'] == 'unknown':
                    training = _signal('limited', 'TRAINING_DIMENSION_NOT_SUPPORTED', refs,
                                       evidenceScope='exact-review-case')
                else:
                    training['status'] = 'limited'
                    training['reasonCodes'].append('TRAINING_DIMENSION_NOT_SUPPORTED')
        elif mismatch.get('value') == 'concentrated_difficulty':
            technical = _signal('limited', 'OWNER_CONCENTRATED_DIFFICULTY', refs,
                                evidenceScope='exact-review-case')

    # Parsed observations can describe actual notation, but are not sufficient to
    # change unknown player prerequisites into 'supported'. Never infer technique
    # from the numeric six-dimensional profile or BPM supplied by a caller.
    observations = None
    structure = context.get('structure') or {}
    chart_binding = context.get('chartBinding') or {}
    if (structure and _same_scope(chart_binding, structure.get('binding'), STRUCTURE_KEYS)
            and scope.get('canonicalChartId') == chart_binding.get('canonicalChartId')
            and structure.get('extractorVersion') == 'bot-r1.2-core-strict-grid-v1'):
        observations = structure
    pb, target = context.get('currentPB'), context.get('targetScore')
    if _number(pb) and pb >= 0 and _number(target) and target > 0:
        if pb >= target:
            progress = _signal('blocked', 'TARGET_ALREADY_ACHIEVED')
        else:
            progress = _signal('limited', 'NUMERICAL_HEADROOM_ONLY', gap=target - pb)
    dimension_progress = context.get('dimensionProgress') or {}
    ceiling = dimension_progress.get('maximumAttainableValue')
    cutoff = dimension_progress.get('currentTop20Cutoff')
    if (progress['status'] != 'blocked'
            and _same_scope(scope, dimension_progress.get('scope'), SCOPE_KEYS)
            and context.get('trainingDimension')
            and dimension_progress.get('dimension') == context['trainingDimension']
            and isinstance(dimension_progress.get('evidenceRef'), str)
            and dimension_progress['evidenceRef']
            and _number(ceiling) and ceiling >= 0 and _number(cutoff) and cutoff >= 0
            and ceiling <= cutoff):
        progress = _signal('blocked', 'DIMENSION_TOP20_SATURATED',
            [dimension_progress['evidenceRef']], dimension=context['trainingDimension'],
            maximumAttainableValue=ceiling, currentTop20Cutoff=cutoff)
        # Dimension Top20 growth saturation does not rule out physical practice.
    return dict(trainingValue=training, technicalFit=technical,
                progressPotential=progress, structureObservations=observations,
                version='bot-r1.2-training-value-v1')
