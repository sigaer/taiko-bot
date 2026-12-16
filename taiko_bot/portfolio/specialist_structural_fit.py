"""Conservative retrieval for structure-backed exercises without a native chart constant."""
from collections import defaultdict
from statistics import median
from .specialist_v2_fit import PRACTICE_FLOOR
from .specialist_similar import structure_distance,judgements
from .practice_structure_limits import SPEED_TRAINING

AXES=('stamina','speed','burst','rhythm','complex')


def structure_reason(entry,axis):
    dims=entry['stimulus']['dimensions']
    if axis=='burst':
        if entry['burst']['supported'] and dims['speed']['coverage']<=.30:
            return f"在 {entry['burst']['bars']} 个小节观测到 {entry['burst']['count']} 组短爆发。"
        return None
    d=dims[axis]
    if not d['supported']:
        return None
    if axis=='speed' and (d['coverage']<SPEED_TRAINING['coverage']
                         or d['metrics']['longestSectionSeconds']<SPEED_TRAINING['longest']):
        return None
    if sum(s['coverage']>=max(.4,d['coverage']*1.6,d['coverage']+.15)
           for k,s in dims.items() if k!=axis and s['supported'])>=2:
        return None
    return d['description']


def extend_without_constants(charts,index,ratings,observed,ambiguous,history,rows,ranks,*,neighbors=None):
    """Compare to nearest rated, played charts before consulting fit or performance.

    An unmeasured target never receives an invented native V2 demand. Precision
    retains its explicit native accuracy_power contract from the accepted round.
    """
    if neighbors is None:
        from .structure_index import StructureIndex
        neighbors = StructureIndex(index, observed)
    tracked_axes=[axis for axis in AXES if axis in ranks]
    retrieved=defaultdict(int)
    for cid,entry in index.items():
        if cid in ratings or 'timing' not in entry or cid in ambiguous:
            continue
        target=charts[cid]
        if target.record and judgements(target,entry['notes']) is None:
            continue
        candidates=[]
        clock=entry['timing']
        for peer in neighbors.candidates(cid):
            other=index[peer]
            if (abs(target.stars-charts[peer].stars)>1 or charts[peer].family==target.family
                    or entry['noteSignature']==other['noteSignature']
                    or abs(clock['whole']['median2sHz']-other['timing']['whole']['median2sHz'])>2.5
                    or not .72<=clock['activeSeconds']/other['timing']['activeSeconds']<=1.40):
                continue
            candidates.append(peer)
        for axis in tracked_axes:
            reason=structure_reason(entry,axis)
            if not reason:
                continue
            retrieved[axis]+=1
            base=dict(source='direct' if target.record else 'similar',demandSource='similar',reasons=[])
            rows.setdefault(cid,{})[axis]=base
            if any(r['kind']=='train_'+axis and r['status']=='REJECT' for r in history.get(cid,[])):
                base['reasons'].append('保留相同谱面与训练方向的历史拒绝')
                continue
            distances=[]
            for peer in candidates:
                worst,typical=structure_distance(entry,index[peer],axis)
                if worst<=1:
                    distances.append((worst,typical,peer))
            peers=[]
            groups=set()
            for worst,_,peer in sorted(distances):
                family=charts[peer].family
                signature=index[peer]['noteSignature']
                if family in groups or signature in groups:
                    continue
                groups.update((family,signature))
                model=ratings[peer]
                peer_fit=rows.get(peer,{}).get(axis,{})
                counts=observed[peer]
                peers.append(dict(id=peer,title=charts[peer].title,distance=round(worst,4),
                    supports=bool(peer_fit.get('rank') and model['actual'][axis]>=PRACTICE_FLOOR*model['demand'][axis]),
                    load=model['ratios'][axis],ngRate=counts['ng']/index[peer]['notes'],okRate=counts['ok']/index[peer]['notes']))
                if len(peers)==5:
                    break
            supported=sum(p['supports'] for p in peers)
            base['reference']=dict(peers=peers,supporters=supported)
            if len(peers)<3 or supported*3<len(peers)*2 or not all(.80<=p['load']<=1.065 for p in peers):
                base['reasons'].append('相似谱的训练需求或个人实绩不足以替代缺失的本谱定数')
                continue
            level=median(p['load'] for p in peers)
            base.update(referenceLoad=level,stage='巩固' if level<.93 else '进阶' if level<=1.015 else '挑战',
                        evidence=reason+f" 个人在 {len(peers)} 张相似谱中有 {supported} 张实绩支持这项训练。")
            ranks[axis].append(cid)
    for axis in tracked_axes:
        def priority(cid):
            row=rows[cid][axis]
            indirect_demand=row.get('demandSource')=='similar'
            level=row['referenceLoad'] if indirect_demand else row['load']
            return (row['stage']=='挑战',abs(level-.96),indirect_demand,row['source']!='direct',cid)
        ranks[axis].sort(key=priority)
        for rank,cid in enumerate(ranks[axis],1):
            rows[cid][axis]['rank']=rank
    return dict(retrieved)
