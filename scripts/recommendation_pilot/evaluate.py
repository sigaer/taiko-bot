"""Synthetic paired report. Real outcome/relevance/acceptance labels are never invented."""
import hashlib
import json
from pathlib import Path
from taiko_bot.recommendation_pilot.cohort import parse_artifact
from taiko_bot.recommendation_pilot.models import run_models
from taiko_bot.recommendation_pilot.evaluation import case_key, metrics, review_queue
from fixtures import aggregate
from test_baseline import baseline_cases


def build_report(previous_reviews=()):
    cases, comparisons = [], []
    for case in baseline_cases():
        # Use actual Core candidates for all arms. PB/goal context comes from one synthetic definition.
        rows = [dict(r, score=None if r['is_unplayed'] else 800000,
                     target_key='practice-score', target_score=1000000 if r['song_id'] % 2 else 920000)
                for r in case['rows']]
        data = aggregate()
        template = data['rows'][0]
        data['identities'] = [dict(songId=r['song_id'], level=r['level'], canonicalChartId=f"synthetic:{r['song_id']}:{r['level']}") for r in rows]
        data['rows'] = [dict(template, canonicalChartId=i['canonicalChartId']) for i in data['identities']]
        # Six deterministic evidence conditions, including total and partial fallback.
        condition = ('reliable', 'missing', 'small-sample', 'uncertain', 'partial', 'identity-conflict')[case['variant']]
        if condition == 'small-sample':
            for r in data['rows']: r['effectiveSampleSize'] = 5
        if condition == 'uncertain':
            for r in data['rows']: r['medianCI'] = [600000, 1100000]
        if condition == 'partial': data['rows'] = data['rows'][::2]
        if condition == 'identity-conflict': data['identities'] += data['identities'][:1]
        outputs = run_models(rows, artifact=None if condition == 'missing' else parse_artifact(data),
                             rating_position=10, catalog_revision='synthetic-catalog-v1')
        item_ids = {f"synthetic:{r['song_id']}:{r['level']}" for r in rows}
        measured = {}
        for model, result in outputs.items():
            projected = [dict(canonicalChartId=f"synthetic:{r['song_id']}:{r['level']}", type=case['dimension']) for r in result]
            # No actual held-out player outcomes or relevance judgments are available.
            measured[model] = metrics(projected, predictions={}, score_labels={}, relevance={},
                                     eligible_ids=item_ids, eligible_types={case['dimension']})
            measured[model]['cohortEvidenceCoverage'] = sum('cohort' in r for r in result) / len(result) if result else 0
        context = dict(caseId=case['case'], inputSha256=case['inputSha256'], condition=condition,
                       catalogRevision='synthetic-catalog-v1', targetDefinition='synthetic-practice-score-v1',
                       modelsVersion='bot-r0-r1-v1', outputs=outputs)
        cases.append(context)
        comparisons.append(dict(caseId=case['case'], condition=condition, metrics=measured,
                                m0Unchanged=outputs['M0'] == rows,
                                m2OrderChanged=[r['song_id'] for r in outputs['M2']] != [r['song_id'] for r in rows],
                                m3PracticeTargets=sum('practice_target_score' in r for r in outputs['M3'])))
    queue = review_queue(cases, previous_reviews)
    return dict(status='candidate-synthetic-validation-only', baseSha='ed03eb65f177e93abcf964d1fe76f8f50b14b4d2',
                caseCount=len(cases), realAgentArtifactUsedInThisRun=False, realOwnerReviewsUsedInThisRun=0,
                realModelEffectiveness='unmeasured', actualAcceptanceRate=None,
                coverageDenominator='same frozen M0 candidate pool per case; not entire catalog',
                comparisons=comparisons, ownerReview=queue)
