"""Source-bound onset rhythm observations; no player weakness inference.

Core owns course, branch and measure tokenization. Beat distances use exact
fractions, seconds integrate BPM changes and DELAY at their literal positions.
12/16/24 mean inter-onset distances of 1/3, 1/4, 1/6 quarter-note beats.
Sparse onsets do not reveal an author's intended grid. Delays break runs.
"""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from math import isfinite, log2
import re

VERSION = 'bot-r1.8-rhythm/1'
COURSES = {1: 'easy', 2: 'normal', 3: 'hard', 4: 'oni', 5: 'ura'}


def _finite(value, *, positive=False):
    value = float(value)
    if not isfinite(value) or (positive and value <= 0):
        raise ValueError('invalid_timing_number')
    return value


def _position(event):
    return {k: event[k] for k in ('measure', 'slot', 'slots', 'beat', 'seconds', 'audioSeconds', 'bpm')}


def _structures(events):
    intervals = []
    for i, (left, right) in enumerate(zip(events, events[1:])):
        distance = Fraction(right['beat']) - Fraction(left['beat'])
        grid = {Fraction(1, 3): 12, Fraction(1, 4): 16, Fraction(1, 6): 24}.get(distance)
        if left['delayEpoch'] != right['delayEpoch'] or left['longEpoch'] != right['longEpoch']:
            grid = None
        intervals.append(dict(index=i, subdivision=grid, beatDistance=str(distance),
            seconds=right['seconds']-left['seconds'], start=_position(left), end=_position(right)))
    runs, mixed, transitions = [], [], []
    start = 0
    while start < len(intervals):
        grid = intervals[start]['subdivision']
        end = start + 1
        while end < len(intervals) and grid is not None and intervals[end]['subdivision'] == grid:
            end += 1
        if grid is not None:
            runs.append(dict(subdivision=grid, intervalCount=end-start, noteCount=end-start+1,
                continuous=end-start >= 2, start=intervals[start]['start'], end=intervals[end-1]['end'],
                measures=sorted({e['measure'] for e in events[start:end+1]})))
        start = end
    for left, right in zip(intervals, intervals[1:]):
        a, b = left['subdivision'], right['subdivision']
        if a and b and a != b:
            transitions.append(dict(fromSubdivision=a, toSubdivision=b, at=left['end'],
                start=left['start'], end=right['end']))
    start = 0
    while start < len(intervals):
        if intervals[start]['subdivision'] is None:
            start += 1
            continue
        end = start + 1
        while end < len(intervals) and intervals[end]['subdivision'] is not None:
            end += 1
        pattern = [i['subdivision'] for i in intervals[start:end]]
        if len(set(pattern)) > 1:
            counts = Counter(pattern)
            mixed.append(dict(start=intervals[start]['start'], end=intervals[end-1]['end'],
                measures=sorted({e['measure'] for e in events[start:end+1]}),
                subdivisions=sorted(counts), intervalCount=len(pattern), noteCount=len(pattern)+1,
                pattern=pattern, beats=float(Fraction(events[end]['beat'])-Fraction(events[start]['beat'])),
                localComplexity=dict(subdivisionKinds=len(counts),
                    transitionCount=sum(a != b for a,b in zip(pattern,pattern[1:])),
                    intervalEntropyBits=-sum(n/len(pattern)*log2(n/len(pattern)) for n in counts.values()))))
        start = end
    motifs = {}
    for width in (3, 4, 6, 8):
        for i in range(len(intervals)-width+1):
            pattern = tuple(v['subdivision'] for v in intervals[i:i+width])
            if None not in pattern and len(set(pattern)) > 1:
                motifs.setdefault(pattern, []).append(intervals[i]['start'])
    repeats = [dict(pattern=list(k), occurrences=v, count=len(v)) for k,v in sorted(motifs.items()) if len(v)>1]
    groups = []
    for grid in (12,16,24):
        if any(r['subdivision']==grid and r['continuous'] for r in runs):
            groups.append('continuous_'+str(grid))
    if any({12,24}.issubset(m['subdivisions']) for m in mixed):
        groups.append('mixed_12_24')
    if 'continuous_16' in groups and not {'continuous_12','continuous_24'} & set(groups):
        groups.append('ordinary_16')
    return dict(intervals=intervals, segments=runs, mixedPatterns=mixed,
        transitions=transitions, repeatedStructures=repeats, groups=groups,
        summary=dict(intervalCounts={str(n):sum(i['subdivision']==n for i in intervals) for n in (12,16,24)},
            longestContinuousNotes={str(n):max((r['noteCount'] for r in runs if r['subdivision']==n),default=0) for n in (12,16,24)},
            transitions12To24=sum(t['fromSubdivision']==12 and t['toSubdivision']==24 for t in transitions),
            transitions24To12=sum(t['fromSubdivision']==24 and t['toSubdivision']==12 for t in transitions),
            longestMixedNotes=max((m['noteCount'] for m in mixed),default=0)))


def extract_rhythm_patterns(raw, *, canonical_chart_id, expected_notes, expected_level):
    """Analyze one mapped SINGLE unbranched course, bounded to 2 MiB/10000 bars.

    Branching, malformed timing and catalog mismatches fail closed to Unknown.
    Event/measure numbering is one-based; slots are zero-based. Time zero is
    #START. audioSeconds = seconds - OFFSET (TJA audio origin convention).
    """
    result = dict(version=VERSION, canonicalChartId=canonical_chart_id, status='unknown', groups=[],
        sourceHash=sha256(raw).hexdigest() if isinstance(raw,bytes) else None)
    try:
        from sakura_taiko_core.parser import tja as core
        match = re.fullmatch(r'song:[1-9][0-9]*:course:([1-5])',canonical_chart_id)
        if not match or not isinstance(raw,bytes) or not 0 < len(raw) <= 2*1024*1024:
            raise ValueError('invalid_source_or_identity')
        if type(expected_notes) is not int or expected_notes<=0 or type(expected_level) is not int or not 1<=expected_level<=10:
            raise ValueError('invalid_catalog_metadata')
        try: text = raw.decode('utf-8-sig')
        except UnicodeDecodeError: text = raw.decode('cp932')
        lines = [core._strip_comment(line).strip() for line in text.splitlines()]
        blocks = [b for b in core._split_courses(lines) if core._COURSE_KEY.get(b.name)==COURSES[int(match[1])] and b.style=='SINGLE']
        if len(blocks)!=1: raise ValueError('course_missing_or_ambiguous')
        block=blocks[0]
        # Verify LEVEL from selected source header without borrowing other courses.
        from .technical_features_r13 import _selected
        header,selected=_selected(text,{1:'Easy',2:'Normal',3:'Hard',4:'Oni',5:'Edit'}[int(match[1])])
        levels=[line.split(':',1)[1].strip() for line in selected if re.match(r'^LEVEL:',line,re.I)]
        if levels!=[str(expected_level)]: raise ValueError('catalog_level_mismatch')
        branched,_=core._expand_branches(block.chart_lines)
        if branched: raise ValueError('branch_semantics_unknown')
        # Core is deliberately forgiving; the adapter rejects discarded syntax.
        for line in block.chart_lines:
            if not line.startswith('#') and not re.fullmatch('[0-9,]+',line): raise ValueError('unsupported_note_syntax')
        starts=[line for line in selected if line.upper().startswith('#START')]
        if starts!=['#START']: raise ValueError('double_or_ambiguous_start')
        if any(line.startswith('#') for line in header+selected[:selected.index('#START')]):
            raise ValueError('pre_start_commands_unsupported')
        bpms=[line.split(':',1)[1] for line in header if re.match(r'^BPM:',line,re.I)]
        if len(bpms)!=1: raise ValueError('initial_bpm_missing_or_ambiguous')
        bpm=_finite(bpms[0],positive=True)
        offsets=[line.split(':',1)[1] for line in header if re.match(r'^OFFSET:',line,re.I)]
        offset=_finite(offsets[0]) if len(offsets)==1 else 0.0
        if len(offsets)>1: raise ValueError('ambiguous_offset')
        measures=core._build_measures(block.chart_lines)
        literal_count=sum(line.count(',') for line in block.chart_lines if not line.startswith('#'))
        if not 0<len(measures)<=10000: raise ValueError('measure_count_limit')
        beat=Fraction(0); now=0.0; ratio=Fraction(1); signature='4/4'; epoch=0; long_epoch=0
        events=[];bars=[];commands=[];long_open=False
        for m,measure in enumerate(measures,1):
            slots=sum(len(c.text) for c in measure.components if isinstance(c,core._NoteChunk))
            if m>literal_count and slots:raise ValueError('unterminated_measure')
            start_time=now;start_beat=beat;slot=0
            for comp in measure.components:
                if isinstance(comp,core._Command):
                    name,arg=comp.name,comp.arg
                    context=dict(command=name,argument=arg,measure=m,slot=slot,seconds=now,beat=str(beat))
                    if name=='MEASURE':
                        if slot or not re.fullmatch(r'[1-9][0-9]*/[1-9][0-9]*',arg): raise ValueError('invalid_or_mid_measure_signature')
                        ratio=Fraction(arg);signature=arg
                    elif name=='BPMCHANGE': bpm=_finite(arg,positive=True)
                    elif name=='DELAY':
                        delay=_finite(arg)
                        if delay<0: raise ValueError('negative_delay_unsupported')
                        now+=delay
                        if delay: epoch+=1
                    elif name not in ('SCROLL','GOGOSTART','GOGOEND','BARLINEON','BARLINEOFF','SECTION'):
                        raise ValueError('unsupported_timing_command:'+name)
                    if name in ('MEASURE','BPMCHANGE','DELAY'): commands.append(context)
                    continue
                step=4*ratio/max(slots,1)
                for note in comp.text:
                    if note in '5679' and not long_open:
                        long_epoch+=1;long_open=True
                    elif note=='8': long_open=False
                    if note in '1234':
                        if long_open: raise ValueError('hit_inside_long_note')
                        events.append(dict(measure=m,slot=slot,slots=slots,note=note,beat=str(beat),
                            seconds=now,audioSeconds=now-offset,bpm=bpm,delayEpoch=epoch,longEpoch=long_epoch))
                    beat+=step;now+=float(step)*60/bpm;slot+=1
            if not slots and m<=literal_count:
                beat+=4*ratio;now+=float(4*ratio)*60/bpm
            if not isfinite(now): raise ValueError('invalid_duration')
            if m<=literal_count:
                bars.append(dict(measure=m,slots=slots,signature=signature,startBeat=str(start_beat),endBeat=str(beat),
                    startSeconds=start_time,endSeconds=now))
        if len(events)!=expected_notes: raise ValueError('catalog_note_count_mismatch')
        result.update(status='available',noteCount=len(events),measureCount=len(bars),events=events,
            measures=bars,timingCommands=commands,offset=offset,**_structures(events),
            limitations=['notation-only; no sticking or weakness inference',
                'inter-onset subdivision, not inferred grid from BPM/density',
                'runs share boundary notes; do not sum run note counts',
                'repeated interval windows may overlap; entropy is descriptive, not calibrated difficulty'])
    except (ValueError,TypeError,UnicodeDecodeError,OverflowError,ZeroDivisionError) as exc:
        result.update(status='unknown',reason=str(exc),groups=[])
    return result
