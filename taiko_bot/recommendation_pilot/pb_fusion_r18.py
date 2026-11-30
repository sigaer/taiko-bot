"""Seven PB ablations on the union pool; historical M0–M3 remain untouched."""
from collections import Counter
from copy import deepcopy
from statistics import median
from .personal_rhythm_r18 import build_profile, personal_fit, usable, residual, comparable, split_family
from .target_selector_r18 import VARIANTS, select_targets
from .actionability import compose_priority


def residual_quality(target, samples):
    # Target's actual PB is never used to assess its own prediction quality.
    if not target or not usable(target):return dict(status='unknown',familyCount=0)
    family_values={}
    for r in samples:
        if usable(r) and split_family(r['familyId'])=='train' and comparable(target,r):
            family_values.setdefault(r['familyId'],[]).append(abs(residual(r)))
    values=[median(v) for v in family_values.values()]
    error=median(values) if values else None
    return dict(status='unknown' if len(values)<5 else 'supported' if error<=.02 else 'poor',
        familyCount=len(values),medianAbsoluteNormalizedResidual=error,sourceFamilies=sorted(family_values),
        thresholdPolicy='at least 5 matched training families; median absolute residual <= 2% ceiling')


def run_fusion(rows, comparisons, rhythm, samples, *, as_of, limit=20, v2_samples=()):
    if type(limit) is not int or limit<0:raise ValueError('invalid_limit')
    by_chart={r['canonicalChartId']:r for r in comparisons}
    sample_map={r['canonicalChartId']:r for r in samples}
    v2_sample_map={r['canonicalChartId']:r for r in v2_samples}
    decisions={};profile_cache={}
    for row in rows:
        chart=row['canonicalChartId'];family=row['prediction'].get('familyId') or 'song:'+str(row['song_id'])
        structure=rhythm.get(chart,dict(status='unknown',groups=[]))
        if structure.get('status')=='available':
            if family not in profile_cache:profile_cache[family]=build_profile(samples,exclude_family=family)
            fit=personal_fit(structure,profile_cache[family])
        else:fit=dict(status='unknown',reason='rhythm_unavailable')
        quality=dict(V1=residual_quality(sample_map.get(chart),samples),
            V2=residual_quality(v2_sample_map.get(chart),v2_samples))
        decisions[chart]={variant:select_targets(row,by_chart[chart],variant=variant,rhythm=structure,
            fit=fit,quality=quality,as_of=as_of) for variant in VARIANTS}
    models={};audits={}
    for variant in VARIANTS:
        models[variant]={}
        for kind in ('stable','pb_challenge'):
            pool=[]
            for row in rows:
                d=decisions[row['canonicalChartId']][variant];action=d['targets'][kind]['action']
                if not action:continue
                item=dict(canonicalChartId=row['canonicalChartId'],title=row['title'],song_id=row['song_id'],
                    level=row['level'],viewerUrl=row['viewerUrl'],currentPB=row['currentPB'],
                    familyId=row['prediction'].get('familyId') or 'song:'+str(row['song_id']),
                    confidence=d['confidence'],selectedAction=deepcopy(action),action=action['action'],
                    actionability=action['actionability'],targetPosition=d['targets'][kind]['targetPosition'])
                item['rankKey']=[0 if d['confidence']=='High' else 1,
                    0 if action['actionability']['readiness']=='ready_now' else 1,
                    -(action['targetScore']-row['currentPB']),row['canonicalChartId']]
                pool.append(item)
            pool.sort(key=lambda r:r['rankKey']);selected=[];families=set()
            for item in pool:
                if len(selected)>=limit:break
                if item['familyId'] in families:continue
                selected.append(item);families.add(item['familyId'])
            priority={r['canonicalChartId'] for r in compose_priority(selected,limit=limit)}
            for rank,item in enumerate(selected,1):item.update(rank=rank,group='A' if item['canonicalChartId'] in priority else 'B')
            models[variant][kind]=selected
        audits[variant]=dict(confidence=dict(Counter(d[variant]['confidence'] for d in decisions.values())),
            executable={kind:sum(d[variant]['targets'][kind]['executableTarget'] is not None for d in decisions.values()) for kind in ('stable','pb_challenge')},
            targetPositions={kind:dict(Counter(d[variant]['targets'][kind]['targetPosition'] for d in decisions.values()
                if d[variant]['targets'][kind]['executableTarget'] is not None)) for kind in ('stable','pb_challenge')})
    return dict(version='bot-r1.8-pb-fusion/1',models=models,decisions=decisions,audit=audits)
