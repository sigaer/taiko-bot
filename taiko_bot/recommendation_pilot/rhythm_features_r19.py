"""Full candidate mapped TJA extraction; rich sequences stay in private JSONL."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from itertools import groupby
from math import log2
from statistics import median
import gzip
import json
import re
from .rhythm_patterns_r18 import extract_rhythm_patterns, COURSES

RHYTHM_FEATURES = ('ratio12', 'ratio16', 'ratio24', 'ratioOther', 'transitionFrequency',
    'transition12To24', 'transition24To12', 'run12', 'run16', 'run24', 'mixedLength',
    'rhythmComplexity', 'patternRepetition', 'colorAlternation', 'sameColorRun',
    'localDensity', 'bpmRange', 'delayCount', 'longestSection',
    'motifDDD', 'motifDDK', 'motifDKD', 'motifDKK', 'motifKDD', 'motifKDK', 'motifKKD', 'motifKKK')


def normalize_groups(result):
    groups=[g for g in result.get('groups',[]) if g!='other_mixed']
    counts=result.get('exactSubdivisionCounts',{})
    rapid={k for k,v in counts.items() if v>=2 and 8<=Fraction(k)<=64}
    if (len(rapid)>1 and rapid-{'8','12','16','24'}) or ('continuous_16' in groups and {'continuous_12','continuous_24'}&set(groups)):
        groups.append('other_mixed')
    result['groups']=groups
    return result


def augment(result):
    events = result['events']; intervals = result['intervals']; n = len(events)
    colors = ['D' if e['note'] in '13' else 'K' for e in events]
    same = [len(list(items)) for _, items in groupby(colors)]
    color_windows = Counter(''.join(colors[i:i+3]) for i in range(max(0, n-2)))
    generalized = []
    for interval in intervals:
        gap = Fraction(interval['beatDistance'])
        subdivision = Fraction(4)/gap if gap > 0 else None
        generalized.append(str(subdivision) if subdivision is not None else None)
        interval['exactSubdivision'] = generalized[-1]
    counts = Counter(generalized); total = max(1, len(intervals))
    entropy = -sum(c/total*log2(c/total) for c in counts.values())
    windows = []; start = 0
    while start < len(events):
        chunk = events[start:start+32]
        duration = chunk[-1]['seconds']-chunk[0]['seconds']
        local = generalized[start:start+len(chunk)-1]; c = Counter(local)
        windows.append(dict(firstEvent=start, lastEvent=start+len(chunk)-1,
            startMeasure=chunk[0]['measure'], endMeasure=chunk[-1]['measure'],
            startSeconds=chunk[0]['seconds'], endSeconds=chunk[-1]['seconds'],
            density=(len(chunk)-1)/duration if duration > 0 else 0,
            colorSequence=''.join(colors[start:start+len(chunk)]), subdivisions=local,
            entropy=-sum(v/max(1,len(local))*log2(v/max(1,len(local))) for v in c.values())))
        start += 16
    continuous = []; run = []
    for i, interval in enumerate(intervals):
        gap = Fraction(interval['beatDistance'])
        connected = (gap <= Fraction(1, 2) and events[i]['delayEpoch'] == events[i+1]['delayEpoch']
                     and events[i]['longEpoch'] == events[i+1]['longEpoch'])
        if connected: run.append(i)
        elif run: continuous.append(run); run = []
    if run: continuous.append(run)
    sections = [dict(firstEvent=r[0], lastEvent=r[-1]+1, noteCount=len(r)+1,
        startMeasure=events[r[0]]['measure'], endMeasure=events[r[-1]+1]['measure'],
        startSeconds=events[r[0]]['seconds'], endSeconds=events[r[-1]+1]['seconds']) for r in continuous]
    summary = result['summary']; longest = summary['longestContinuousNotes']
    transitions = sum(a != b for a, b in zip(generalized, generalized[1:]))
    motif = Counter(tuple(generalized[i:i+4]) for i in range(max(0,len(generalized)-3)))
    features = dict(ratio12=counts['12']/total, ratio16=counts['16']/total, ratio24=counts['24']/total,
        ratioOther=sum(v for k,v in counts.items() if k not in ('12','16','24'))/total,
        transitionFrequency=transitions/total,
        transition12To24=summary['transitions12To24']/total, transition24To12=summary['transitions24To12']/total,
        run12=longest['12'], run16=longest['16'], run24=longest['24'], mixedLength=summary['longestMixedNotes'],
        rhythmComplexity=entropy, patternRepetition=sum(v-1 for v in motif.values())/max(1,sum(motif.values())),
        colorAlternation=sum(a!=b for a,b in zip(colors,colors[1:]))/total,
        sameColorRun=max(same,default=0), localDensity=max((w['density'] for w in windows),default=0),
        bpmRange=max(e['bpm'] for e in events)-min(e['bpm'] for e in events),
        delayCount=sum(c['command']=='DELAY' for c in result['timingCommands']),
        longestSection=max((s['noteCount'] for s in sections), default=0))
    features.update({'motif'+k:color_windows[k]/max(1,n-2) for k in ('DDD','DDK','DKD','DKK','KDD','KDK','KKD','KKK')})
    result.update(features=features, colorSequence=''.join(colors), sameColorRuns=same,
        colorPatternCounts=dict(color_windows), localWindows=windows, continuousSections=sections,
        exactSubdivisionCounts=dict(counts))
    return normalize_groups(result)


def extract(raw, chart, notes, star):
    result = extract_rhythm_patterns(raw, canonical_chart_id=chart, expected_notes=notes, expected_level=star)
    if result['status'] == 'available':
        result['extractionStatus'] = 'successful'; return augment(result)
    reason = result.get('reason', '')
    # Recover sequence evidence with honest partial status on catalog mismatch.
    if reason in ('catalog_note_count_mismatch', 'catalog_level_mismatch', 'invalid_catalog_metadata'):
        try:
            from sakura_taiko_core.parser import tja as core
            try: text = raw.decode('utf-8-sig')
            except UnicodeDecodeError: text = raw.decode('cp932')
            lines = [core._strip_comment(line).strip() for line in text.splitlines()]
            course = int(chart.split(':')[-1])
            blocks = [b for b in core._split_courses(lines) if core._COURSE_KEY.get(b.name) == COURSES[course] and b.style == 'SINGLE']
            if len(blocks) != 1: raise ValueError('ambiguous_course')
            from .technical_features_r13 import _selected
            _, selected = _selected(text, {1:'Easy',2:'Normal',3:'Hard',4:'Oni',5:'Edit'}[course])
            levels = [int(line.split(':')[1]) for line in selected if re.match(r'^LEVEL:',line,re.I)]
            actual_notes = sum(sum(c in '1234' for c in line) for line in blocks[0].chart_lines if not line.startswith('#'))
            recovered = extract_rhythm_patterns(raw, canonical_chart_id=chart, expected_notes=actual_notes, expected_level=levels[0])
            if recovered['status'] == 'available':
                recovered.update(extractionStatus='partial', reason=reason, eligibleForProfile=False,
                    expectedNotes=notes, expectedStar=star)
                return augment(recovered)
        except (ValueError, IndexError, TypeError, UnicodeDecodeError):
            pass
    unsupported = ('unsupported', 'branch_semantics', 'course_missing', 'ambiguous_start', 'pre_start')
    result['extractionStatus'] = 'unsupported_format' if any(s in reason for s in unsupported) else 'parser_failure'
    return result


def pipeline(rows, features, metadata, mapping, tja_root, output):
    results = {}; sources = {}; count = Counter(); read_paths = set()
    root = tja_root.resolve()
    with gzip.open(output/'rhythm-sequences.jsonl.gz', 'wt', encoding='utf-8') as stream:
        for row in rows:
            chart = row['canonicalChartId']; key = row['song_id'], row['level']
            relative = mapping.get(row['song_id'])
            result = dict(canonicalChartId=chart, status='unknown', extractionStatus='missing_chart', groups=[], reason='mapped_chart_missing')
            if relative:
                path = (root/relative).resolve()
                if path.is_relative_to(root) and path.is_file():
                    try:
                        with path.open('rb') as handle: raw = handle.read(2*1024*1024+1)
                        read_paths.add(str(path)); f = features.get(key, {}); m = metadata.get(key) or {}
                        result = extract(raw, chart, int(f.get('combo') or m.get('max_combo') or 0), row.get('star'))
                        sources[chart] = dict(relativePath=relative, sha256=sha256(raw).hexdigest())
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as error:
                        result.update(extractionStatus='parser_failure', reason=type(error).__name__+':'+str(error))
            count[result['extractionStatus']] += 1
            result.setdefault('eligibleForProfile', result['extractionStatus'] == 'successful')
            stream.write(json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False)+'\n')
            results[chart] = {k:v for k,v in result.items() if k in ('canonicalChartId','status','extractionStatus','reason',
                'sourceHash','groups','summary','noteCount','measureCount','features','eligibleForProfile','exactSubdivisionCounts')}
    return results, sources, dict(attempted=len(rows), readFiles=len(read_paths),
        statuses={k: count[k] for k in ('successful','partial','unsupported_format','missing_chart','parser_failure')},
        selection='every supplied valid PB candidate; exact mapped paths only; no directory walk')
