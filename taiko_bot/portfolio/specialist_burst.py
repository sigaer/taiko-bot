"""Count repeatable short runs independently from the sustained-handspeed model."""
from gzip import open as open_gzip
import json
from math import isfinite
from statistics import median

from .stimulus_p2 import _runs
from .practice_structure_limits import BURST


def short_runs(events):
    times = [float(e['seconds']) for e in events]
    if not all(isfinite(t) for t in times) or any(t >= u for t,u in zip(times,times[1:])):
        raise ValueError('invalid event order')
    gaps = [u-t for t,u in zip(times,times[1:])]
    rapid = [gap <= .085 and a['longEpoch']==b['longEpoch'] and a['delayEpoch']==b['delayEpoch']
             for a,b,gap in zip(events,events[1:],gaps)]
    # An interruption of just one slightly slower hit does not create a new exercise.
    # Group close runs before checking their duration so sustained streams cannot be split into bursts.
    groups = []
    for a,b in _runs(rapid,minimum=3):
        if groups and times[a]-times[groups[-1][1]] < .20 and (
                events[a]['longEpoch'],events[a]['delayEpoch']) == (
                events[groups[-1][1]]['longEpoch'],events[groups[-1][1]]['delayEpoch']):
            groups[-1]=(groups[-1][0],b)
        else:
            groups.append((a,b))
    sections=[(a,b) for a,b in groups if b-a>=4 and .18<=times[b]-times[a]<=1.4
              and sum(rapid[a:b])>=.8*(b-a)]
    bars=len({events[a]['measure'] for a,_ in sections})
    durations=[times[b]-times[a] for a,b in sections]
    return dict(count=len(sections),bars=bars,seconds=sum(durations),medianSeconds=median(durations) if durations else 0,
                maxHits=max((b-a+1 for a,b in sections),default=0),
                supported=len(sections)>=BURST['groups'] and bars>=BURST['bars'])


def load_bursts(path, references):
    """The caller authenticates the archived stream and its chart-level extraction results."""
    bursts={}
    seen=set()
    with open_gzip(path,'rt',encoding='utf-8') as stream:
        for line in stream:
            try:
                row=json.loads(line)
                cid=row['canonicalChartId']
                if cid not in references:
                    continue
                if cid in seen:
                    bursts.pop(cid,None)
                    continue
                seen.add(cid)
                if (row.get('sourceHash')!=references[cid] or row.get('extractionStatus')!='successful'
                        or row.get('eligibleForProfile') is not True or row.get('status')!='available'):
                    continue
                measured=short_runs(row['events'])
                bursts[cid]=dict(measured,sourceHash=references[cid])
            except (TypeError,KeyError,ValueError,IndexError):
                continue
    return bursts
