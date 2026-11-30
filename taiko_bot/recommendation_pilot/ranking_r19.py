"""Evidence-first stable/challenge ranking, with family and difficulty diversity."""
from collections import Counter
from .actionability import compose_priority


def rank(rows, decisions, variant, kind, limit=20):
    pool=[]
    for row in rows:
        d=decisions[row['canonicalChartId']][variant]; t=d['targets'][kind]
        if not t['action']: continue
        q=d['quality'][t['sourceModel']]; ceiling=row['scoreCeiling']
        gain=t['executableTarget']-row['currentPB']; error=q['medianAbsoluteNormalizedError']
        error_scale=max(error*ceiling,100)
        key=[{'High':0,'Medium':1,'Low':2,'Insufficient':3}[d['confidence']],
            0 if q['status']=='strong' else 1,
            error, 0 if d['agreement']['state']=='Agreement' else 1,
            {'Normal Performance':0,'Unknown':1,'Systematic Overprediction':2,'Systematic Underperformance':2}.get(d['personalRhythm']['status'],1),
            {'strong':0,'limited':1,'unknown':2}[d['cohort']['quality']],
            -min(gain/error_scale,1), -(ceiling-row['currentPB'])/ceiling]
        pool.append(dict(canonicalChartId=row['canonicalChartId'], title=row['title'], song_id=row['song_id'],
            level=row['level'],star=row['star'],currentPB=row['currentPB'],familyId=row['familyId'],
            viewerUrl=row['viewerUrl'],confidence=d['confidence'],selectedAction=t['action'],
            action=t['action']['action'],actionability=t['action']['actionability'],
            targetPosition=t['targetPosition'],rankKey=key,sourceModel=t['sourceModel'],
            reason='个人样本外误差优先；比较校准区间，再核查节奏、群体与提升空间',
            normalizedResidualError=error,modelAgreement=d['agreement']['state'],
            rhythmFit=d['personalRhythm']['status']))
    # Error bands are empirical; diversity operates only inside the same confidence,
    # residual-quality band, so it never promotes weak evidence to fill a quota.
    from .intelligence_r19 import quantile
    cutoffs=[quantile([r['normalizedResidualError'] for r in pool],q) for q in (.25,.5,.75)]
    for item in pool:
        item['rankKey'][2]=sum(item['normalizedResidualError']>v for v in cutoffs if v is not None)
    selected=[]; families=set(); course_counts=Counter()
    while pool and len(selected)<limit:
        pool.sort(key=lambda r:(r['rankKey'][:6],course_counts[r['level']],r['rankKey'][6:],r['canonicalChartId']))
        item=pool.pop(0)
        if item['familyId'] in families:continue
        selected.append(item);families.add(item['familyId']);course_counts[item['level']]+=1
    priority={r['canonicalChartId'] for r in compose_priority(selected,limit=limit)}
    for i,row in enumerate(selected,1):row.update(rank=i,group='A' if row['canonicalChartId'] in priority else 'B')
    return selected
