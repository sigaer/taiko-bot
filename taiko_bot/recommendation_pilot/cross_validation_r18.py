"""Compare independent model outputs; never fit or blend their algorithms."""
from collections import Counter
from copy import deepcopy
from math import isfinite
import re

VERSION = 'bot-r1.8-cross-validation/1'
FIELDS = ('stableScoreEstimate','predictedPB','scoreCeiling','stableNeighborCount','pbNeighborCount','reliability')


def number(v):
    return type(v) in (int,float) and isfinite(v)


def normalize(chart, current_pb, prediction, *, model, input_revision):
    if not re.fullmatch(r'song:[1-9][0-9]*:course:[1-5]',chart): raise ValueError('invalid_chart_id')
    p=deepcopy(prediction or {})
    reasons=list(p.get('reasonCodes',[]))
    if not p: reasons.append('model_output_missing')
    if p.get('canonicalChartId',chart)!=chart: reasons.append('model_identity_mismatch')
    if p.get('inputRevision')!=input_revision: reasons.append('model_input_revision_mismatch')
    values={k:p.get(k) for k in FIELDS}
    for k,v in values.items():
        if v is not None and (not number(v) or v<0): reasons.append('invalid_'+k)
    if number(values['reliability']) and values['reliability']>1: reasons.append('invalid_reliability_scale')
    for k in ('stableNeighborCount','pbNeighborCount'):
        if values[k] is not None and type(values[k]) is not int: reasons.append('invalid_'+k)
    for k in ('stableScoreEstimate','predictedPB','scoreCeiling'):
        if values[k] is not None and (type(values[k]) is not int or values[k]<=0): reasons.append('invalid_'+k)
    if p.get('personalPB') is not None and p['personalPB']!=current_pb: reasons.append('personal_pb_mismatch')
    available=p.get('status')=='available' and not reasons
    return dict(model=model,canonicalChartId=chart,personalPB=current_pb,inputRevision=input_revision,
        status='available' if available else 'unavailable',candidateCovered=p.get('candidateCovered',p.get('status')=='available'),
        reasonCodes=sorted(set(reasons)),**values,estimateSemantics=p.get('estimateSemantics',{}),
        referenceScoreCeiling=p.get('referenceScoreCeiling',p.get('scoreCeiling')),
        referenceRollSpeedIPS=p.get('referenceRollSpeedIPS'),
        scoreCeilingMeaning=p.get('scoreCeilingMeaning'),modelSpecificEvidence=p,
        independentAlgorithm=p.get('independentAlgorithm'),notSuccessProbability=True)


def compare(v1, v2, *, agreement_fraction=.01):
    """1% of shared modeled ceiling is a review policy, not calibrated accuracy.

    Both-valid-but-incomparable is retained separately: missing comparable
    semantics must never be mislabeled agreement or numerical disagreement.
    """
    if not 0<=agreement_fraction<=.1: raise ValueError('invalid_agreement_policy')
    if (v1['canonicalChartId'],v1['personalPB'],v1['inputRevision'])!=(v2['canonicalChartId'],v2['personalPB'],v2['inputRevision']):
        raise ValueError('comparison_scope_mismatch')
    valid=[v['status']=='available' for v in (v1,v2)]
    diffs={};reasons=[]
    ceilings=[v.get('referenceScoreCeiling',v['scoreCeiling']) for v in (v1,v2)]
    ceilings=[v for v in ceilings if number(v) and v>0]
    threshold=min(ceilings)*agreement_fraction if len(ceilings)==2 else None
    if all(valid):
        for key in ('stableScoreEstimate','predictedPB'):
            semantics=[v['estimateSemantics'].get(key) for v in (v1,v2)]
            if all(number(v[key]) for v in (v1,v2)) and semantics[0] and semantics[0]==semantics[1]:
                diffs[key]=dict(v1=v1[key],v2=v2[key],delta=v2[key]-v1[key],
                    absoluteDifference=abs(v2[key]-v1[key]),withinPolicy=abs(v2[key]-v1[key])<=threshold if threshold is not None else None)
        if not diffs or threshold is None:
            state='both_valid_incomparable';reasons.append('shared_estimate_semantics_or_ceiling_missing')
        else: state='both_agree' if all(d['withinPolicy'] for d in diffs.values()) else 'both_disagree'
    else: state='v1_only' if valid[0] else 'v2_only' if valid[1] else 'neither_valid'
    return dict(canonicalChartId=v1['canonicalChartId'],personalPB=v1['personalPB'],state=state,
        models=dict(V1=v1,V2=v2),differences=diffs,reasonCodes=reasons,
        agreementPolicy=dict(ceilingFraction=agreement_fraction,scoreTolerance=threshold,validated=False),
        predictionsAveraged=False)


def compare_pool(personal_pbs, v1, v2, *, input_revision, agreement_fraction=.01):
    rows=[]
    for chart in sorted(set(personal_pbs)|set(v1)|set(v2)):
        models=[normalize(chart,personal_pbs.get(chart),source.get(chart),model=name,input_revision=input_revision)
                for name,source in (('V1',v1),('V2',v2))]
        rows.append(compare(*models,agreement_fraction=agreement_fraction))
    return dict(version=VERSION,rows=rows,coverage=dict(union=len(rows),
        states=dict(Counter(r['state'] for r in rows)),
        candidateIntersection=sum(all(r['models'][m]['candidateCovered'] for m in ('V1','V2')) for r in rows),
        candidateV1Only=sum(r['models']['V1']['candidateCovered'] and not r['models']['V2']['candidateCovered'] for r in rows),
        candidateV2Only=sum(r['models']['V2']['candidateCovered'] and not r['models']['V1']['candidateCovered'] for r in rows)))


def core_output(row, input_revision):
    p=deepcopy(row['prediction'])
    p.update(canonicalChartId=row['canonicalChartId'],personalPB=row['currentPB'],inputRevision=input_revision,
        candidateCovered=True,independentAlgorithm='existing-core-v1',
        estimateSemantics=dict(stableScoreEstimate='personal-stable-score',predictedPB='personal-pb-score'))
    return p
