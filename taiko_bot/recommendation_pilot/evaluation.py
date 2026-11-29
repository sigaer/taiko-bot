"""Paired evaluation with explicit labels and separate interest/acceptance reporting."""
import hashlib
import json
import math
from statistics import mean, median


def case_key(context):
    """Include input snapshot, catalog, target and output/model versions, never a player ID."""
    return hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def metrics(rows, *, predictions, score_labels, relevance, eligible_ids, eligible_types, k=5):
    """IDs are canonical; predictions are explicit point estimates, NOT recommended targets.

    Score labels must be held-out observations in the same score definition/window.
    Relevance is an independently judged nonnegative graded label. Missing top-K labels
    make ranking metrics unavailable rather than silently treating them as irrelevant.
    """
    if type(k) is not int or k < 1:
        raise ValueError('k must be positive')
    ids = [r['canonicalChartId'] for r in rows]
    if len(ids) != len(set(ids)) or not set(ids) <= set(eligible_ids):
        raise ValueError('Evaluation requires unique eligible chart identities')
    if any(not _finite(v) or v < 0 or v > 4 for v in relevance.values()):
        raise ValueError('Relevance must be a grade in [0,4]')
    errors = [abs(predictions[c] - score_labels[c]) for c in ids
              if _finite(predictions.get(c)) and _finite(score_labels.get(c))]
    top = ids[:k]
    p = ndcg = None
    if top and all(c in relevance for c in eligible_ids):
        # Missing result slots count against precision; ideal ranking uses the shared pool.
        p = sum(relevance[c] > 0 for c in top) / k
        def dcg(values):
            return sum((2 ** value - 1) / math.log2(i + 2) for i, value in enumerate(values))
        ideal = dcg(sorted((relevance[c] for c in eligible_ids), reverse=True)[:k])
        ndcg = dcg([relevance[c] for c in top]) / ideal if ideal else None
    types = {r['type'] for r in rows}
    if not types <= set(eligible_types):
        raise ValueError('Unknown recommendation type')
    return dict(MAE=mean(errors) if errors else None, MedianAE=median(errors) if errors else None,
                scoreLabelCount=len(errors), PrecisionAtK=p, NDCGAtK=ndcg, K=k,
                CandidateCoverage=len(set(ids)) / len(eligible_ids) if eligible_ids else None,
                TypeCoverage=len(types) / len(eligible_types) if eligible_types else None)


def interest_metrics(exposed_items, feedback):
    """A voluntary 'want to try' is interest, not an actual play or acceptance outcome."""
    if type(exposed_items) is not int or exposed_items < 0:
        raise ValueError('Invalid exposure denominator')
    interests = {event['itemKey'] for event in feedback if event['choice'] == '想试试'}
    if len(interests) > exposed_items:
        raise ValueError('Interest exceeds exposures')
    return dict(exposures=exposed_items, interestedItems=len(interests),
                expressedInterestRate=len(interests) / exposed_items if exposed_items else None,
                actualAcceptanceRate=None, actualAcceptanceReason='No observed play/acceptance labels')


def review_queue(cases, previous_reviews):
    """Reuse exact prior judgments; changed input/output requires a new review key."""
    previous = {r['caseKey']: r for r in previous_reviews}
    seen, queue = set(), []
    for case in cases:
        key = case_key(case)
        if key in seen:
            continue
        seen.add(key)
        queue.append(dict(caseKey=key, case=case, review=previous.get(key),
                          status='reused' if key in previous else 'pending'))
    return queue
