"""Final catalog-eligible delivery of frozen R1.6 model evaluations.

This is an explicit delivery projection, including for M0. The original model
output is never edited. Experimental models can refill from their evaluated
full pools using their existing policies; M0 retains only its original slate.
"""
from copy import deepcopy

from .actionability import compose_priority
from .cohort_models_r14 import canonical
from .cohort_models_r15 import _deprioritized
from .cohort_models_r16 import _priority_action
from .composition_r16 import compose_candidates

VERSION = 'bot-r1.7.1-catalog-delivery/1'


def refine_delivery(run, *, authority, personal_by_chart=None, metadata_by_chart=None, limit=20):
    """Apply the existing current-CN authority before quota/diversity selection.

    No hash equivalence, Cohort field, prediction or newly invented availability
    rule is required. Identity is the canonical song/course, as in R1.5.
    """
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError('Display limit must be between 0 and 20')
    personal_by_chart = personal_by_chart or {}
    charts = authority.get('charts', {})

    def active(row):
        entry = charts.get(f"{row['song_id']}:{row['level']}", {})
        return (entry.get('chartId') == canonical(row)
                and entry.get('policies', {}).get('cn_current_playable', {}).get('eligible') is True)

    models, audits = {}, {}
    for model in ('M0', 'M1', 'M2', 'M3'):
        source = run['models']['M0'] if model == 'M0' else run['evaluatedModels'][model]
        eligible = [row for row in source if active(row)]
        excluded = [dict(canonicalChartId=canonical(row),
                         reason='CURRENT_CATALOG_DIFFICULTY_NOT_PLAYABLE',
                         evidence=deepcopy(charts.get(f"{row['song_id']}:{row['level']}", {}).get('policies', {}).get('cn_current_playable')))
                    for row in source if not active(row)]
        composition = None
        if model in ('M1', 'M3'):
            composed = compose_candidates(eligible, limit=limit, metadata_by_chart=metadata_by_chart)
            selected, composition = composed['rows'], composed['audit']
        else:
            selected = deepcopy(eligible[:limit])
        ids = {canonical(row) for row in selected}
        if model == 'M0':
            priority_inputs = [row for row in run['audit'].get('M0', {}).get('priority', [])
                               if canonical(row) in ids]
        else:
            priority_inputs = [_priority_action(row, row['targetContextR16'],
                personal_by_chart.get(canonical(row)), model=model) for row in selected]
            if model == 'M3':
                priority_inputs = [row for row in priority_inputs if not _deprioritized(row)]
        audit = deepcopy(run['audit'].get(model, {}))
        audit.update(selectedCount=len(selected), composition=composition,
                     priority=compose_priority(priority_inputs, limit=limit))
        for field in ('EvidenceConsultedCharts', 'ParticipatingCharts', 'TargetAssessmentCharts'):
            audit['selected'+field] = [chart for chart in audit.get(field[0].lower()+field[1:], []) if chart in ids]
        audit['selectedCalibrationActions'] = [row for row in audit.get('calibrationActions', []) if canonical(row) in ids]
        audit['deliveryR171'] = dict(version=VERSION, sourceCount=len(source),
            catalogEligibleCount=len(eligible), excluded=excluded,
            addedCharts=[canonical(row) for row in selected if canonical(row) not in
                         {canonical(r) for r in run['models'][model]}],
            removedCharts=[canonical(row) for row in run['models'][model] if canonical(row) not in ids],
            originalModelUnchanged=True,
            policy='original-slate-catalog-projection-no-refill' if model == 'M0'
                   else 'catalog-filter-before-existing-full-pool-composition')
        models[model], audits[model] = selected, audit
    return dict(version=VERSION, models=models, audit=audits)
