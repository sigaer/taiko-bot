"""Measure rhythm and colour stability over bound onset intervals, including independent closing windows."""
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import groupby
from math import isclose, isfinite
from statistics import median

from .stimulus_p2 import _runs, _windows

TECH=('stamina','speed','burst','rhythm','complex')
GRID={Fraction(1,3):12,Fraction(1,4):16,Fraction(1,6):24}


def validate(sequence, cid, source, total):
    events, intervals, measures = sequence['events'],sequence['intervals'],sequence['measures']
    if (not source or sequence['canonicalChartId']!=cid or sequence['sourceHash']!=source
            or sequence['status']!='available' or sequence['extractionStatus']!='successful'
            or sequence['eligibleForProfile'] is not True or total!=sequence['noteCount'] or len(events)!=total
            or len(intervals)!=total-1 or total<2 or not measures or sequence['measureCount']!=len(measures)):
        raise ValueError('时序身份、提取状态或音符总数不一致')
    spans={}
    for i,m in enumerate(measures,1):
        a,b=m['startSeconds'],m['endSeconds']
        if (m['measure']!=i or not isfinite(a) or not isfinite(b) or a>=b
                or (i>1 and not isclose(spans[i-1][1],a,abs_tol=1e-6))):
            raise ValueError('小节边界不完整')
        spans[i]=(a,b)
    for e in events:
        a,b=spans[e['measure']]
        if (e['note'] not in ('1','2','3','4') or not a-1e-6<=e['seconds']<=b+1e-6
                or not isfinite(e['bpm']) or e['bpm']<=0):
            raise ValueError('音符时间、颜色或速度无效')
    for i,(l,r,v) in enumerate(zip(events,events[1:],intervals)):
        distance=Fraction(r['beat'])-Fraction(l['beat'])
        elapsed=r['seconds']-l['seconds']
        linked=l['delayEpoch']==r['delayEpoch'] and l['longEpoch']==r['longEpoch']
        if (distance<=0 or elapsed<=0 or r['measure']<l['measure'] or v['index']!=i
                or not isclose(v['seconds'],elapsed,abs_tol=1e-7) or Fraction(v['beatDistance'])!=distance
                or v['subdivision']!=(GRID.get(distance) if linked else None)
                or any(v[pos][key]!=e[key] for pos,e in [('start',l),('end',r)] for key in ('measure','beat','seconds'))):
            raise ValueError('音符间隔及位置无法与原时序对应')
    return spans


def mark_sections(predicate,times,min_hits,min_seconds):
    mask=[False]*len(predicate)
    for a,b in _runs(predicate):
        if b-a+1>=min_hits and times[b]-times[a]>=min_seconds:
            mask[a:b]=[True]*(b-a)
    return mask


def competition(events,gaps,active,grids):
    times=[e['seconds'] for e in events]
    rates={w:_windows(times,active,w) for w in (1,2,4)}
    n=len(gaps)
    masks={
        'stamina':mark_sections([ok and g<=.45 and s>=6 and l>=6.5 for ok,g,s,l in zip(active,gaps,rates[2],rates[4])],times,2,4),
        'speed':mark_sections([ok and g<=.205 and hz>=9.5 for ok,g,hz in zip(active,gaps,rates[2])],times,8,1.5),
        'burst':mark_sections([ok and g<=.085 for g,ok in zip(gaps,active)],times,5,.18),
        'rhythm':[False]*n,'complex':[False]*n}
    colors=['D' if e['note'] in ('1','3') else 'K' for e in events]
    changes=[]
    for i in range(1,n):
        if active[i-1] and active[i] and grids[i] and grids[i-1] and grids[i]!=grids[i-1]:
            changes.append(i)
    for i in changes:
        for j in range(max(0,i-2),min(n,i+3)):
            if all(active[min(j,i):max(j,i)+1]):
                masks['rhythm'][j]=True
    # Keep ordinary colour alternation distinct from high-speed compound playing.
    # Require either the established sustained speed mask or a contiguous rapid
    # run. A mean rate across uneven eighths and sixteenths cannot establish it.
    rapid=mark_sections([ok and g<=.105 for ok,g in zip(active,gaps)],times,6,0)
    for a,b in _runs([fast or short for fast,short in zip(masks['speed'],rapid)]):
        for i in range(a,b-4):
            end=min(b,i+7)
            switches=sum(colors[j]!=colors[j+1] for j in range(i,end))
            if switches>=3:
                masks['complex'][i:end]=[True]*(end-i)
    return masks,rates,changes,colors


def analyze(sequence,cid,source,total):
    spans=validate(sequence,cid,source,total)
    ev,intervals=sequence['events'],sequence['intervals']
    times=[e['seconds'] for e in ev]
    gaps=[v['seconds'] for v in intervals]
    active=[g<=2 and a['longEpoch']==b['longEpoch'] and a['delayEpoch']==b['delayEpoch']
            for g,a,b in zip(gaps,ev,ev[1:])]
    grids=[v['subdivision'] if ok else None for v,ok in zip(intervals,active)]
    masks,rates,changes,colors=competition(ev,gaps,active,grids)
    width=3
    motifs={}
    bars_by_motif=defaultdict(set)
    bar_hist=defaultdict(Counter)
    for i in range(len(gaps)-width+1):
        if all(active[i:i+width]):
            grid='/'.join(v['beatDistance'] for v in intervals[i:i+width])
            motif=grid+' '+''.join(colors[i:i+width+1])
            motifs[i]=motif
            bar=ev[i]['measure']
            bars_by_motif[motif].add(bar)
            bar_hist[bar][motif]+=1
    recurring=[False]*len(gaps)
    for i,m in motifs.items():
        if len(bars_by_motif[m])>=2:
            recurring[i:i+width]=[True]*width
    changes_at=set(changes)
    mixed=[False]*len(gaps)
    for a,b in _runs(active):
        for i in range(a,b-5):
            if sum(j in changes_at for j in range(i,i+6))>=3:
                mixed[i:i+6]=[True]*6
    pressure=[any(masks[d][i] for d in ('speed','burst','complex')) or mixed[i] or
              (masks['rhythm'][i] and rates[2][i]>=8) for i in range(len(gaps))]
    # A stable phrase may change colours or contain ordinary sixteenths.
    # Require recurring timing+colour vocabulary outside locally demanding intervals.
    steady=[rep and not hard for rep,hard in zip(recurring,pressure)]
    pieces=[]
    active_seconds=0.
    for i,g in enumerate(gaps):
        if active[i]:
            pieces.append((i,active_seconds,active_seconds+g))
            active_seconds+=g
    if not active_seconds:
        raise ValueError('无有效演奏时间')
    switch_set=set(changes)
    all_changes={i for i in range(1,len(gaps)) if active[i-1] and active[i] and
                 intervals[i-1]['beatDistance']!=intervals[i]['beatDistance']}
    def summarize(start,end):
        chosen=[(i,min(b,end)-max(a,start)) for i,a,b in pieces if a<end and b>start]
        length=sum(w for _,w in chosen)
        if length<=0:
            return dict(seconds=0,stable=0,competing={d:0 for d in TECH},dominantLoad=0)
        def share(mask):
            return sum(w for i,w in chosen if mask[i])/length
        return dict(seconds=length,stable=share(steady),repeat=share(recurring),dominantLoad=share(pressure),
                    competing={d:share(masks[d]) for d in TECH},
                    median2sHz=median(rates[2][i] for i,_ in chosen),
                    gridChangesPer100=100*sum(i in switch_set for i,_ in chosen)/len(chosen),
                    allTimingChangesPer100=100*sum(i in all_changes for i,_ in chosen)/len(chosen),
                    bpmMin=min(ev[i]['bpm'] for i,_ in chosen),bpmMax=max(ev[i]['bpm'] for i,_ in chosen),
                    peak1sHz=max(rates[1][i] for i,_ in chosen),
                    peak4sHz=max(rates[4][i] for i,_ in chosen),
                    startBar=ev[chosen[0][0]]['measure'],endBar=ev[chosen[-1][0]+1]['measure'])
    whole=summarize(0,active_seconds)
    tail=summarize(.75*active_seconds,active_seconds)
    lastbar=ev[-1]['measure']
    wall_start=spans[max(1,lastbar-3)][0]
    offset=sum(max(0,min(times[i+1],wall_start)-times[i]) for i,_,_ in pieces)
    last_four=summarize(offset,active_seconds)
    # Locate the last substantial technical phrase even if followed by a quiet outro.
    major=[]
    for a,b in _runs(pressure):
        if times[b]-times[a]>=1.5 or b-a>=12:
            major.append((a,b))
    # Also detect repeated bursts across a phrase, separated by short recovery intervals.
    for bar in sorted({e['measure'] for e in ev}):
        left,right=spans[bar][0],spans[min(bar+1,lastbar)][1]
        grouped=[(i,w) for i,a,b in pieces if times[i]<right and times[i+1]>left
                 if (w:=min(right,times[i+1])-max(left,times[i]))>0]
        if grouped and sum(w for i,w in grouped if masks['burst'][i])>=1.2:
            major.append((grouped[0][0],grouped[-1][0]+1))
    by_index={i:(a,b) for i,a,b in pieces}
    boundary=.75*active_seconds
    tail_start=next(times[i]+boundary-start for i,start,end in pieces if start<=boundary<end)
    latest=None
    late_phrases=[]
    if major:
        a,b=max(major,key=lambda ab:(ab[1],-ab[0]))
        latest=summarize(by_index[a][0],by_index[b-1][1])
        latest.update(startSeconds=times[a],endSeconds=times[b])
        for a,b in set(major):
            if by_index[b-1][1]>boundary:
                region=summarize(max(boundary,by_index[a][0]),by_index[b-1][1])
                region.update(startSeconds=max(tail_start,times[a]),endSeconds=times[b])
                late_phrases.append(region)
    similarities=[]
    for bar,h in sorted(bar_hist.items()):
        def overlap(other):
            return sum((h & other).values()) / max(sum(h.values()),sum(other.values()))
        prior=[bar_hist[k] for k in (bar-1,bar-2,bar-4) if k in bar_hist]
        if prior:
            similarities.append(max(map(overlap,prior)))
    counted=[i for i,_,_ in pieces]
    freq=Counter(motifs.values()).most_common(1)
    count=len(counted)
    lengths=[]
    same_color=[]
    for a,b in _runs(active):
        lengths.extend(sum(1 for _ in seq)+1 for _,seq in groupby(intervals[a:b],key=lambda v:v['beatDistance']))
        same_color.extend(sum(1 for _ in seq) for _,seq in groupby(colors[a:b+1]))
    commands=[{'bar':c['measure'],'seconds':c['seconds'],'type':c['command'],'value':c['argument']}
              for c in sequence['timingCommands'] if c['command'] in ('BPMCHANGE','DELAY')]
    return dict(whole=whole,lastQuarter=tail,lastFourBars=last_four,lastTechnical=latest,
                latePhrases=sorted(late_phrases,key=lambda s:(s['startSeconds'],s['endSeconds'])),
                quarters=[summarize(active_seconds*q/4,active_seconds*(q+1)/4) for q in range(4)],
                patternStability=median(similarities) if similarities else 0,
                dominantPattern=freq[0][0] if freq else None,dominantOccurrences=freq[0][1] if freq else 0,
                subdivisions={str(k):sum(grids[i]==k for i in counted)/count for k in (12,16,24)},
                transitionPositions=[dict(bar=ev[i]['measure'],seconds=times[i],before=grids[i-1],after=grids[i]) for i in changes],
                allTimingTransitions=[dict(bar=ev[i]['measure'],seconds=times[i],before=intervals[i-1]['beatDistance'],
                                          after=intervals[i]['beatDistance']) for i in sorted(all_changes)],
                practiceBars=len({ev[i]['measure'] for i in counted if steady[i]}),
                gridChangesPer100=100*len(changes)/count,
                colorChangesPer100=100*sum(colors[i]!=colors[i+1] for i in counted)/count,
                longestSameGrid=max(lengths,default=0),longestSameColor=max(same_color,default=0),
                timingChanges=commands,bpmRange=[min(e['bpm'] for e in ev),max(e['bpm'] for e in ev)],
                activeSeconds=active_seconds,notes=total,sourceHash=source)
