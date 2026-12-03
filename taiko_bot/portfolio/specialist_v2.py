"""Third-round specialist using Rating V2's own six labels and two rounds of scoped feedback."""
from .contracts import EvidenceBundle, ModuleResult, QUOTAS, RecommendationAction
from .specialist_p2_profile import V2_AXES
from .specialist_v2_fit import fit

LABELS={axis:label for axis,(label,_) in V2_AXES.items()}


def choose(rows, axes, charts):
    weak={d for d in axes if axes[d]['coverage']>=20 and axes[d]['relativeDeficit']>=.01}
    options=[(cid,axis,result) for cid,results in rows.items() for axis,result in results.items() if result['eligible']]
    def priority(option):
        cid,axis,row=option
        return (row['previous']!='ACCEPT', row['stage']=='挑战', row['actual'] is None,
                abs(row['load']-.96), cid,axis)
    options.sort(key=priority)
    picked=[]
    used=set()
    def take(match):
        for cid,axis,row in options:
            family=charts[cid].family
            if family not in used and match(cid,axis,row):
                used.add(family)
                picked.append((cid,axis))
                return True
        return False
    for target in sorted(weak,key=lambda d:(-axes[d]['relativeDeficit'],d)):
        if len(picked)>=QUOTAS['specialist']:
            break
        take(lambda c,d,r:d==target)
    while len(picked)<3 and take(lambda c,d,r:d in weak):
        pass
    while len(picked)<QUOTAS['specialist'] and take(lambda c,d,r:r['previous']=='ACCEPT'):
        pass
    # Retain an adjusted exercise only after the new native evaluator independently admits it.
    while len(picked)<QUOTAS['specialist'] and take(lambda c,d,r:r['previous']=='ADJUST'):
        pass
    while len(picked)<QUOTAS['specialist']:
        covered={axis for _,axis in picked}
        if not take(lambda c,d,r:d not in covered) and not take(lambda c,d,r:True):
            break
    return picked,weak


def prepare(charts, axes, observations, ranked, stimuli, bursts, feedback):
    chart_map={c.chart_id:c for c in charts}
    candidates={cid for ids in ranked.values() for cid in ids}
    rows={}
    for cid in sorted((candidates | set(feedback)) & set(chart_map)):
        rows[cid]={axis:fit(chart_map[cid],axis,observations.get(cid),stimuli.get(cid),bursts.get(cid),feedback.get(cid,()))
                   for axis in LABELS}
    picked,weak=choose(rows,axes,chart_map)
    return dict(selected=picked,weak=sorted(weak),profile=axes,rows=rows,
                candidates=len(candidates),eligible=sum(any(v['eligible'] for v in x.values()) for x in rows.values()))


def generate(snapshot):
    data=snapshot.context['specialist_v2']
    charts={c.chart_id:c for c in snapshot.charts}
    actions=[]
    for cid,dim in data['selected']:
        c=charts[cid]
        row=data['rows'][cid][dim]
        weak=dim in data['weak']
        summary=('当前相对弱项' if weak else '专项训练机会')+f"，V2 需求为该维度个人能力的 {row['load']:.0%}"
        evidence=EvidenceBundle('中',summary,dict(dimension=dim,weak=weak,fit=row,model='native-rating-v2',
                sourceHash=c.evidence['rhythm']['sourceHash']))
        actions.append(RecommendationAction('specialist',cid,'train_'+dim,
            f'当前 PB {c.current_pb:,}' if c.current_pb else '暂无该谱 PB',
            f"练习{LABELS[dim]} · {row['stage']}",row['evidence'],evidence,
            weak_dimensions=(dim,) if weak else ()))
    return ModuleResult('specialist',tuple(actions),dict(candidates=data['candidates'],eligible=data['eligible']))
