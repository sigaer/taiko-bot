"""Feature-level assessment of the frozen Batch 2 static timeline.

Availability describes a stated capability, never audio alignment or dynamic play.
"""
from collections import Counter
import math
from .policies import FEATURES

def assess(record, course):
    base={'sourceHash':record.get('sourceHash'),'parserVersion':record.get('parserVersion'),
        'parserStatus':record.get('status','INVALID'),'rawAvailability':'AVAILABLE',
        'diagnostics':list(record.get('diagnostics',[])), 'features':{name:'UNAVAILABLE' for name in FEATURES},
        'scope':{'time':'chart-relative milliseconds','branch':'enumerated static paths',
            'absoluteMusicAlignment':'NEEDS_VALIDATION','dynamicLevelhold':'NEEDS_VALIDATION'}}
    chart=record.get('courses',{}).get(course)
    if not chart:
        base['diagnostics'].append('COURSE_NOT_PARSED');return base
    paths=chart.get('paths',{}); commands={x['command'] for x in record.get('rawCommands',[])}
    vector=base['features']; summaries={}
    for name,path in paths.items():
        try:
            notes=[e for e in path['eventTimeline'] if e['kind']=='NOTE' and e['type'] in '1234']
            times=[e['timeMs'] for e in notes]
            valid=(all(type(t) in (int,float) and math.isfinite(t) for t in times)
                and times==sorted(times) and len(times)==path['noteCount'])
            if not valid: raise ValueError('INVALID_NOTE_SEQUENCE')
            peak=0; left=0
            for right,t in enumerate(times):
                while t-times[left]>=1000: left+=1
                peak=max(peak,right-left+1)
            intervals=Counter(round(b-a,6) for a,b in zip(times,times[1:]))
            summaries[name]={'noteCount':len(notes),'bigNotes':sum(e['type'] in '34' for e in notes),
                'peakNotesInHalfOpen1000ms':peak,'relativeIntervalHistogramMs':dict(sorted(intervals.items())),
                'longNoteDiagnostics':path.get('diagnostics',[])}
        except (KeyError,TypeError,ValueError,OverflowError) as error:
            base['diagnostics'].append(f'FEATURE_PATH_UNAVAILABLE:{name}:{type(error).__name__}')
    if not summaries: return base
    static='AVAILABLE' if len(summaries)==len(paths) else 'PARTIAL'
    vector.update(basicNoteSequence=static,bigNotes=static,measure=static,localDensity=static,
        bpm='PARTIAL' if 'BPMCHANGE' in commands else static,
        delay='PARTIAL' if 'DELAY' in commands else static,
        offset='NEEDS_VALIDATION',scroll='NEEDS_VALIDATION' if record.get('hasScroll') else static,
        branch='NEEDS_VALIDATION' if 'LEVELHOLD' in commands else 'PARTIAL' if 'BRANCHSTART' in commands else static,
        roll='PARTIAL' if any(p['longNoteDiagnostics'] for p in summaries.values()) else static,
        balloon='PARTIAL' if any(p['longNoteDiagnostics'] for p in summaries.values()) else 'NEEDS_VALIDATION',
        rhythmFeatures='PARTIAL', patternFeatures='UNAVAILABLE')
    if chart.get('playerSides'):
        vector={k:('PARTIAL' if v=='AVAILABLE' else v) for k,v in vector.items()}
        base['features']=vector
    base['staticPaths']=summaries
    return base
