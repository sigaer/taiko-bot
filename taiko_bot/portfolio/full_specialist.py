"""Specialist replay over the catalog index; only personal evidence is player scoped."""
from collections import Counter
from .contracts import EvidenceBundle, ModuleResult, RecommendationAction
from .precision_fit import rank_full_precision, rank_key, structure_issues
from .specialist_complex import rank_complex
from .specialist_similar import judgements, references
from .specialist_v2 import LABELS
from .specialist_v2_fit import PHYSICAL, PRACTICE_FLOOR, fit


def evaluate_pool(charts, index, ratings, pools, axes, history, ambiguous):
    observed={}
    for cid,model in ratings.items():
        row=index[cid]
        if (cid not in ambiguous and 'timing' in row and model['actual']
                and row['notes']==model['totalNotes'] and charts[cid].record):
            actual=judgements(charts[cid],row['notes'])
            if actual:
                observed[cid]=actual
    from .structure_index import StructureIndex
    neighbors = StructureIndex(index, observed)
    evaluations={}
    ranks={}
    for axis,ids in pools.items():
        eligible=[]
        for cid in ids:
            chart=charts[cid]
            entry=index[cid]
            model=ratings[cid]
            status='direct' if chart.record else 'similar'
            reasons=[]
            row=dict(source=status)
            if cid in ambiguous:
                reasons.append('个人成绩存在冲突')
            if 'error' in entry:
                reasons.append(entry['error'])
            if entry['notes']!=model['totalNotes']:
                reasons.append('国行谱面与 V2 音符数不一致')
            if chart.record and cid not in observed:
                reasons.append('本谱判定不完整或不一致')
            if not reasons:
                peers=None
                transfer=None
                if status=='similar':
                    peers=references(cid,axis,charts,index,ratings,observed,neighbors=neighbors)
                    row['reference']=peers
                    if not peers['eligible']:
                        reasons.append('独立相似谱数量或实绩支持不足')
                    transfer=f"个人在 {len(peers['peers'])} 张相似谱中有 {peers['supporters']} 张实绩支持这项练习。"
                prior=history.get(cid,[])
                base=fit(chart,axis,model,entry['stimulus'],entry['burst'],prior,precision_transfer=transfer,
                         precision_timing=entry['timing'] if axis=='accuracy_power' else None, include_reached_complex=True)
                if axis in PHYSICAL and status=='direct' and competing_bottlenecks(model,axis):
                    reasons.append('本谱目标维度实绩离训练需求较远，同时其他技术维度已超出个人能力且实绩不足')
                reasons.extend(base['reasons'])
                if any(h['kind']=='train_'+axis and h['status']=='REJECT' for h in prior):
                    reasons.append('保留相同谱面与训练方向的历史拒绝')
                row.update(stage=base.get('stage'),load=base.get('load'),evidence=base.get('evidence'))
                if axis=='accuracy_power':
                    if 'precisionMix' in base:
                        row['precisionMix']=base['precisionMix']
                    if axes[axis]['relativeDeficit']<.01 or axes[axis]['coverage']<20:
                        reasons.append('当前精度弱项证据不足')
                    m=entry['timing']
                    reasons.extend(structure_issues(m))
                    if not reasons:
                        miss=(observed[cid]['ng']/entry['notes'] if status=='direct' else peers['medianNgRate'])
                        key=rank_key((cid,dict(timeline=m,stage=base['stage'],load=base['load'],
                                     otherLoads={k:model['ratios'][k] for k in PHYSICAL})),miss_rate=miss)
                        row['evidence']=(f"整谱稳定练习覆盖 {m['whole']['stable']:.0%}，最后四分之一 {m['lastQuarter']['stable']:.0%}。"
                             +(f"本谱记录 {observed[cid]['ok']} 可、{observed[cid]['ng']} 不可。" if status=='direct' else transfer))
                else:
                    key=(base.get('stage')=='挑战',abs(model['ratios'][axis]-.96),status!='direct',cid)
                    if transfer and row['evidence']:
                        row['evidence']+=' '+transfer
                if not reasons:
                    eligible.append((key,cid))
            row['reasons']=list(dict.fromkeys(reasons))
            evaluations.setdefault(cid,{})[axis]=row
        if axis=='accuracy_power':
            ranks[axis]=rank_full_precision((key for key,_ in eligible),observed)
        else:
            ranks[axis]=[cid for _,cid in sorted(eligible)]
        for rank,cid in enumerate(ranks[axis],1):
            evaluations[cid][axis]['rank']=rank
    from .specialist_structural_fit import extend_without_constants
    extra=extend_without_constants(charts,index,ratings,observed,ambiguous,history,evaluations,ranks,neighbors=neighbors)
    if 'complex' in ranks:
        ranks['complex'] = rank_complex(ranks['complex'],evaluations,ratings,index,observed,axes['complex'])
    return evaluations,ranks,extra


def competing_bottlenecks(model,axis):
    actual=model['actual']
    demand=model['demand']
    if actual[axis]>=PRACTICE_FLOOR*demand[axis]:
        return []
    return [other for other in PHYSICAL if other!=axis and model['ratios'][other]>1
            and actual[other]<PRACTICE_FLOOR*demand[other]]


def select(ranks,weak,charts,axes):
    """Cover diagnosed weaknesses first, then the least represented supported dimensions."""
    selected=[]
    used=set()
    def take(axis,candidates):
        for cid in candidates:
            if charts[cid].family not in used:
                selected.append((cid,axis))
                used.add(charts[cid].family)
                return True
        return False
    for axis in weak:
        take(axis,ranks.get(axis,[]))
    while len(selected)<3 and any(take(axis,ranks.get(axis,[])) for axis in weak):
        pass
    while len(selected)<6:
        counts=Counter(axis for _,axis in selected)
        if not any(take(axis,ranks[axis]) for axis in sorted(ranks,key=lambda d:(counts[d],-axes[d]['relativeDeficit'],d))):
            break
    return selected


class SpecialistSelection:
    def __init__(self,choices,rows,charts,weak,prior):
        self.choices=choices
        self.rows=rows
        self.charts=charts
        self.weak=weak
        self.prior=prior

    def generate(self,snapshot):
        actions=[]
        for cid,axis in self.choices:
            row=self.rows[cid][axis]
            chart=self.charts[cid]
            old=self.prior.get((cid,axis))
            source=chart.evidence['rhythm']['sourceHash']
            if (old and 'trainingMode' not in row and row['source']=='direct' and old.evidence.details['sourceHash']==source and
                    old.evidence.details['fit']['load']==row.get('load') and bool(old.weak_dimensions)==(axis in self.weak)):
                actions.append(old)
                continue
            same_chart=row['source']=='direct'
            status=f'当前 PB {chart.current_pb:,}' if same_chart and chart.current_pb else '本谱已有实绩' if same_chart else '本谱暂无实绩'
            summary='当前相对弱项' if axis in self.weak else '专项训练机会'
            if row.get('demandSource')=='similar':
                summary+='，本谱缺少原生定数，训练难度依据相似谱估计'
            else:
                summary+=f"，原生需求为个人能力的 {row['load']:.0%}"
            actions.append(RecommendationAction('specialist',cid,'train_'+axis,status,
                '练习'+LABELS[axis]+' · '+row.get('trainingMode',row['stage']),row['evidence'],
                EvidenceBundle('中' if same_chart and row.get('demandSource')!='similar' else '有限',summary,
                               dict(model='full-catalog-v2',dimension=axis,sourceHash=source,fit=row)),
                weak_dimensions=(axis,) if axis in self.weak else ()))
        return ModuleResult('specialist',tuple(actions))
