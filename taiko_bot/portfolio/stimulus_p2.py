"""Measure chart stimulus on frozen R1.9 hit timelines, without opening TJA files.

Thresholds describe the physical exercise offered by a chart. They are expressed
in seconds, hit rates, occupied measures and fraction of active hit time. No
player scores, BPM-only thresholds or recommendation verdicts enter this model.
"""
from bisect import bisect_left
from collections import Counter
import gzip
from itertools import groupby
import json
from math import isclose, isfinite
import re
from statistics import median

from .phase2_contract import ChartStimulus, DimensionStimulus
from .practice_structure_limits import SPEED_STIMULUS, STAMINA, RHYTHM, COMPLEX


def _runs(mask, minimum=1):
    """Half-open consecutive interval indices; (a,b) spans hits a through b."""
    start = None
    for i, use in enumerate(mask):
        if use and start is None:
            start = i
        elif not use and start is not None:
            if i - start >= minimum:
                yield start, i
            start = None
    if start is not None and len(mask) - start >= minimum:
        yield start, len(mask)


def _windows(times, connected, width):
    """Centered fixed wall-time windows, clipped to their uninterrupted hit segment."""
    rates = [0.] * len(connected)
    for a, b in _runs(connected):
        for i in range(a, b):
            middle = (times[i] + times[i+1]) / 2
            left = max(times[a], min(middle-width/2, times[b]-width))
            lo = bisect_left(times, left, a, b+1)
            hi = bisect_left(times, left+width, lo, b+1)
            rates[i] = (hi-lo) / width
    return rates


def _sections(runs, times, bars, active):
    durations = [times[b] - times[a] for a, b in runs]
    seconds = sum(durations)
    recovery = [times[c] - times[b] for (_, b), (c, _) in zip(runs, runs[1:])]
    return seconds, min(1., seconds / active), dict(
        sectionCount=len(runs), longestSectionSeconds=max(durations, default=0.),
        longestSections=[dict(startMeasure=bars[a], endMeasure=bars[b],
                              startSeconds=times[a], endSeconds=times[b])
                         for a,b in sorted(runs, key=lambda span: times[span[1]]-times[span[0]], reverse=True)[:3]],
        medianRecoverySeconds=median(recovery) if recovery else None,
        maxRecoverySeconds=max(recovery, default=None))


def _consecutive_bars(sections, times, bars, spans):
    """Count adjacent measures each substantially occupied by one rapid section."""
    best = 0
    for a,b in sections:
        covered = Counter()
        for i in range(a,b):
            # Split the onset interval at actual bar boundaries, including changes
            # of meter or BPM. Multibar silent gaps never belong to speed sections.
            for bar in range(bars[i], bars[i+1]+1):
                start, end = spans[bar]
                covered[bar] += max(0., min(end,times[i+1])-max(start,times[i]))
        qualifying = sorted(k for k,v in covered.items() if v >= .55*(spans[k][1]-spans[k][0]))
        for _, seq in groupby(enumerate(qualifying), key=lambda entry: entry[1]-entry[0]):
            best = max(best, sum(1 for _ in seq))
    return best


def _physical(times, gaps, bars, spans, active_mask, active):
    rates = {w:_windows(times, active_mask, w) for w in (1, 2, 4)}
    # Short gaps alone may be an isolated burst. The two-second window, rapid
    # interval share, occupied measures and song-level coverage test persistence.
    fast_mask = [valid and gap <= .205 and r >= 9.5 for valid,gap,r in zip(active_mask,gaps,rates[2])]
    rapid = []
    for a,b in _runs(fast_mask):
        seconds = times[b]-times[a]
        if seconds >= 1.5 and sum(g<=.105 for g in gaps[a:b]) >= .5*(b-a):
            rapid.append((a,b))
    duration, coverage, speed = _sections(rapid,times,bars,active)
    measures = _consecutive_bars(rapid,times,bars,spans)
    speed.update(peak1sHz=max(rates[1]), peak2sHz=max(rates[2]), peak4sHz=max(rates[4]),
                 longestFastMeasures=measures, shortestHitIntervalSeconds=min(g for g,v in zip(gaps,active_mask) if v),
                 medianHitIntervalSeconds=median(g for g,v in zip(gaps,active_mask) if v))
    supported = (duration >= SPEED_STIMULUS['seconds'] and coverage >= SPEED_STIMULUS['coverage']
                 and measures >= SPEED_STIMULUS['bars'] and speed['longestSectionSeconds'] >= SPEED_STIMULUS['longest'])
    speed_result = DimensionStimulus(supported, duration, coverage,
        f"高速段共 {duration:.1f} 秒，占有效时长 {coverage:.0%}，最长持续 {speed['longestSectionSeconds']:.1f} 秒"
        f"，单段最多连续覆盖 {measures} 小节；1/2/4 秒窗口峰值 {speed['peak1sHz']:g}/{speed['peak2sHz']:g}/{speed['peak4sHz']:g} 击/秒。",
        speed)

    load_mask = [valid and g<=.45 and short>=6 and long>=6.5 for valid,g,short,long in
                 zip(active_mask,gaps,rates[2],rates[4])]
    dense = [(a,b) for a,b in _runs(load_mask) if times[b]-times[a]>=4]
    duration, coverage, stamina = _sections(dense,times,bars,active)
    recovery = stamina['medianRecoverySeconds']
    interval = f"段间恢复中位数 {recovery:.1f} 秒" if recovery is not None else "无可比较的段间恢复间隔"
    supported = (duration >= STAMINA['seconds'] and coverage >= STAMINA['coverage']
                 and stamina['longestSectionSeconds'] >= STAMINA['longest'])
    stamina_result = DimensionStimulus(supported,duration,coverage,
        f"持续密集段 {len(dense)} 处，共 {duration:.1f} 秒，占有效时长 {coverage:.0%}，"
        f"最长 {stamina['longestSectionSeconds']:.1f} 秒，{interval}。", stamina)
    return speed_result, stamina_result


def _rhythm(times, grids, bars, active):
    # Mark only the immediate neighbourhood of a switch. A single triplet
    # pickup followed by a long straight run cannot label that entire run.
    mask = [False]*len(grids)
    transitions = Counter()
    motifs = Counter()
    max_run = {12:0,16:0,24:0}
    mixed_seconds = 0.
    for a,b in _runs([g in max_run for g in grids]):
        for key, items in groupby(range(a,b), key=grids.__getitem__):
            indexes = list(items)
            max_run[key] = max(max_run[key],len(indexes)+1)
            if key in (12,24) and len(indexes)>=6:
                mask[indexes[0]:indexes[-1]+1] = [True]*len(indexes)
        previous_end = a
        for i in range(a+1,b):
            if grids[i] != grids[i-1]:
                transitions[f'{grids[i-1]}→{grids[i]}'] += 1
                left, right = max(a,i-3), min(b,i+3)
                mask[left:right] = [True]*(right-left)
                mixed_seconds += times[right]-times[max(previous_end,left)]
                previous_end = right
        # Count non-overlapping occurrences per mixed four-interval motif.
        last_end = {}
        for i in range(a,b-3):
            motif = tuple(grids[i:i+4])
            if len(set(motif))>1 and i>=last_end.get(motif,-1):
                motifs[motif] += 1
                last_end[motif] = i+4
    sections = list(_runs(mask, minimum=4))
    duration, coverage, metrics = _sections(sections,times,bars,active)
    metrics.update(subdivisionCounts={str(k):grids.count(k) for k in max_run},
                   longestRunNotes={str(k):v for k,v in max_run.items()}, transitions=dict(transitions),
                   mixedSeconds=mixed_seconds, repeatedMixedMotifs=sum(n>=2 for n in motifs.values()))
    supported = (coverage>=RHYTHM['coverage'] and duration>=RHYTHM['seconds']
                 and (sum(transitions.values())>=RHYTHM['transitions'] or max(max_run[12],max_run[24])>=RHYTHM['run']))
    return DimensionStimulus(supported,duration,coverage,
        f"12/16/24 分之间转换 {sum(transitions.values())} 次，混合节奏附近累计 {mixed_seconds:.1f} 秒；"
        f"节奏练习段覆盖 {coverage:.0%}，重复混合型 {metrics['repeatedMixedMotifs']} 种。",metrics)


def _complex(times, colors, gaps, bars, active_mask, active):
    mask = [False]*len(gaps)
    transitions = 0
    max_switches = 0
    connected_intervals = 0
    max_pair_types = 0
    # In a short connected phrase require both colours, changes of colour
    # and same-colour grouping, or a full run of rapid alternating hits.
    for a,b in _runs([ok and g<=.27 for g,ok in zip(gaps,active_mask)]):
        switches = [colors[i]!=colors[i+1] for i in range(a,b)]
        connected_intervals += b-a
        transitions += sum(switches)
        for i in range(a,b-6):
            count = sum(switches[i-a:i-a+7])
            max_switches = max(max_switches,count)
            if 3<=count<=6 or (count==7 and times[i+7]-times[i]<=.8):
                # Distinct DD / DK / KD / KK pairs distinguish a simple
                # alternating phrase from one with repeated colours and switches.
                max_pair_types = max(max_pair_types,len(set(zip(colors[i:i+7],colors[i+1:i+8]))))
                mask[i:i+7] = [True]*7
    sections=list(_runs(mask,minimum=7))
    duration, coverage, metrics=_sections(sections,times,bars,active)
    longest = max((b-a+1 for a,b in sections),default=0)
    metrics.update(longestMixedNotes=longest, rapidColorSwitches=transitions,
                   connectedSwitchFraction=transitions/connected_intervals if connected_intervals else None,
                   maxColorPairTypesPerEightNotes=max_pair_types, maxSwitchesPerEightNotes=max_switches)
    supported = duration>=COMPLEX['seconds'] and coverage>=COMPLEX['coverage'] and longest>=COMPLEX['notes']
    return DimensionStimulus(supported,duration,coverage,
        f"密集 DON/KAT 切换 {transitions} 次，符合混色分组的段落共 {duration:.1f} 秒，"
        f"占有效时长 {coverage:.0%}，最长连续 {longest} 音。",metrics)


def _measure(sequence):
    events = sequence['events']
    intervals = sequence['intervals']
    if (len(events)<2 or len(intervals)!=len(events)-1 or sequence['noteCount']!=len(events)):
        raise ValueError('incomplete_timeline')
    times = [float(e['seconds']) for e in events]
    bpms = [float(e['bpm']) for e in events]
    bars = [e['measure'] for e in events]
    spans = {m['measure']:(float(m['startSeconds']),float(m['endSeconds'])) for m in sequence['measures']}
    if (not all(isfinite(t) for t in times) or not all(isfinite(b) and b>0 for b in bpms)
            or not all(isfinite(a) and isfinite(b) and b>a for a,b in spans.values())
            or any(t<spans[k][0]-.00001 or t>spans[k][1]+.00001 for k,t in zip(bars,times))
            or any(a>b for a,b in zip(bars,bars[1:]))):
        raise ValueError('invalid_timing_or_measure')
    gaps = [b-a for a,b in zip(times,times[1:])]
    if any(g<=0 or not isclose(g,float(v['seconds']),rel_tol=.00001,abs_tol=1e-8) for g,v in zip(gaps,intervals)):
        raise ValueError('invalid_inter_onset_time')
    if any(e['note'] not in ('1','2','3','4') for e in events):
        raise ValueError('unrecognized_hit')
    # Exclude unscored long-note and DELAY crossings, leading/trailing silence
    # and inter-hit pauses longer than two seconds from the active-time base.
    # Recovery gaps use elapsed wall time and include these breaks.
    active_mask = [g<=2 and a['delayEpoch']==b['delayEpoch'] and a['longEpoch']==b['longEpoch']
                   for a,b,g in zip(events,events[1:],gaps)]
    active = sum(g for g,ok in zip(gaps,active_mask) if ok)
    if active<=0:
        raise ValueError('no_active_hit_intervals')
    speed, stamina = _physical(times,gaps,bars,spans,active_mask,active)
    grids=[v['subdivision'] if ok else None for v,ok in zip(intervals,active_mask)]
    rhythm=_rhythm(times,grids,bars,active)
    complex_stimulus=_complex(times,[e['note'] in ('1','3') for e in events],gaps,bars,active_mask,active)
    return ChartStimulus(sequence['canonicalChartId'],sequence['sourceHash'],'available',
        dict(speed=speed,stamina=stamina,rhythm=rhythm,complex=complex_stimulus),
        dict(activeSeconds=active, elapsedSeconds=times[-1]-times[0], noteCount=len(events),
             bpmMin=min(bpms),bpmMax=max(bpms), model='interval-stimulus/2'))


def _missing(chart_id, source_hash, reason):
    return ChartStimulus(chart_id, source_hash or '', 'unavailable', {}, {'reason':reason})


def prepare(sequence_path, charts):
    """Stream the cached extraction, checking exact chart, source and extraction status."""
    references = {c.chart_id:c.evidence.get('rhythm') or {} for c in charts}
    result = {k:_missing(k,v.get('sourceHash'),'no_bound_timeline') for k,v in references.items()}
    seen = set()
    with gzip.open(sequence_path,'rt',encoding='utf-8') as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry,dict) or not isinstance(entry.get('canonicalChartId'),str):
                continue
            cid=entry['canonicalChartId']
            if cid not in references:
                continue
            ref=references[cid]
            source=ref.get('sourceHash')
            if cid in seen:
                result[cid] = _missing(cid,source,'ambiguous_cached_timeline')
                continue
            seen.add(cid)
            if not (isinstance(source,str) and re.fullmatch('[a-f0-9]{64}',source)
                    and ref.get('canonicalChartId')==cid and entry.get('sourceHash')==source
                    and all(row.get('eligibleForProfile') is True and row.get('extractionStatus')=='successful'
                            and row.get('status')=='available' for row in (ref,entry))):
                result[cid]=_missing(cid,source,'unverified_extraction_or_source')
                continue
            try:
                result[cid]=_measure(entry)
            except (TypeError, KeyError, ValueError, IndexError, ArithmeticError):
                result[cid]=_missing(cid,source,'invalid_hit_timeline')
    return result
