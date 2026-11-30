"""Explicit V2 registration for R1.8 only, sharing every original B4 gate.

The original public evaluator still registers only Core. Neither model names nor
evidence are rewritten. M0–M3 keep the original evaluator and default contract.
"""
from .actionability import _evaluate, evaluate as core_evaluate, target_hash

V2_MODEL = 'v2-local-pb/1'
V2_RULE = 'v2-local-pb/train-family-iqr-neighbors/1'


def evaluate(action, evidence, *, as_of):
    p = evidence.get('prediction') or {}
    if p.get('modelVersion') == V2_MODEL:
        return _evaluate(action, evidence, as_of=as_of, prediction_contract=(V2_MODEL, V2_RULE))
    return core_evaluate(action, evidence, as_of=as_of)


def target_action(row, target, kind, as_of):
    prediction = row['prediction']; evidence = prediction.get('evidence')
    if (prediction.get('status') != 'available' or not evidence
            or type(target) is not int or target <= row['currentPB']):
        return None
    reference=prediction.get('referenceScoreCeiling',prediction.get('scoreCeiling'))
    if type(reference) is not int or target>reference:return None
    action = dict(evidence['scope'], intent='score_improvement', subtype='score_target',
                  horizon='near_term', target_score=target)
    action['targetHash'] = target_hash(action)
    return dict(kind=kind, targetScore=target, gain=target-row['currentPB'], action=action,
                actionability=evaluate(action, evidence, as_of=as_of))
