"""Use independent charts from the same player, selected by structure before examining outcomes."""
from statistics import median

from .crown import _count
from .specialist_v2_fit import PHYSICAL, PRACTICE_FLOOR


def judgements(chart, notes):
    fields=[_count(chart.record,k+'_cnt') for k in ('good','ok','ng')]
    if None in fields or sum(fields)!=notes or notes<=0:
        return None
    return dict(zip(('good','ok','ng'),fields))


def structure_distance(target,other,axis):
    """Maximum normalized deviation keeps each individual descriptor inside its band."""
    t,o=target['timing'],other['timing']
    w,v=t['whole'],o['whole']
    deltas=[abs(target['stars']-other['stars']), abs(w['median2sHz']-v['median2sHz'])/2.5,
            abs(w['peak4sHz']-v['peak4sHz'])/3,abs(w['stable']-v['stable'])/.20,
            abs(t['lastQuarter']['stable']-o['lastQuarter']['stable'])/.25,
            abs(t['colorChangesPer100']-o['colorChangesPer100'])/20,
            abs(t['subdivisions']['24']-o['subdivisions']['24'])/.09]
    if axis=='accuracy_power':
        deltas.append(abs(t['patternStability']-o['patternStability'])/.30)
    elif axis=='burst':
        deltas.append(abs(target['burst']['seconds']/w['seconds']-other['burst']['seconds']/v['seconds'])/.12)
    else:
        deltas.append(abs(target['stimulus']['dimensions'][axis]['coverage']-
                          other['stimulus']['dimensions'][axis]['coverage'])/.22)
    return max(deltas),median(deltas)


def references(cid,axis,charts,structures,ratings,observed,*,neighbors=None):
    target=structures[cid]
    rating=ratings[cid]
    distances=[]
    for other in (neighbors.candidates(cid) if neighbors else observed):
        if charts[cid].family==charts[other].family or target['noteSignature']==structures[other]['noteSignature']:
            continue
        model=ratings[other]
        gap=abs(rating['ratios'][axis]-model['ratios'][axis])/.12
        if gap>1 or abs(charts[cid].stars-charts[other].stars)>1:
            continue
        other_gap=max(abs(rating['ratios'][k]-model['ratios'][k]) for k in PHYSICAL)/.25
        if other_gap>1:
            continue
        worst,typical=structure_distance(target,structures[other],axis)
        if worst<=1:
            distances.append((max(worst,gap,other_gap),typical,gap,other))
    peers=[]
    used=set()
    for worst,typical,gap,other in sorted(distances):
        group=charts[other].family
        signature=structures[other]['noteSignature']
        if group in used or signature in used:
            continue
        used.update((group,signature))
        counts=observed[other]
        notes=structures[other]['notes']
        model=ratings[other]
        if axis=='accuracy_power':
            supports=counts['ok']>=4 and counts['ok']>=8*counts['ng'] and counts['ng']/notes<=.005
        else:
            supports=model['actual'][axis]>=PRACTICE_FLOOR*model['demand'][axis]
        peers.append(dict(id=other,title=charts[other].title,distance=round(worst,4),supports=supports,
                          okRate=counts['ok']/notes,ngRate=counts['ng']/notes))
        if len(peers)==5:
            break
    supporters=sum(r['supports'] for r in peers)
    return dict(peers=peers,supporters=supporters,eligible=len(peers)>=3 and supporters*3>=len(peers)*2,
                medianNgRate=median(r['ngRate'] for r in peers) if peers else None,
                medianOkRate=median(r['okRate'] for r in peers) if peers else None)
