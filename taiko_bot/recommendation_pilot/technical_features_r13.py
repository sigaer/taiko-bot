"""Bounded, source-bound TJA observations. No hand-technique or player inference.

Core remains the authority for course/bar parsing. This adapter adds a strict
selected-course timing reader because Core intentionally discards command times.
Literal-bar disagreement or unknown timing commands make timed features unknown.
Source-verified boundary measures explicitly override Core's stale first-bar
measure metadata only inside this adapter, never in Core or M0.
"""
from collections import Counter
from bisect import bisect_left
from hashlib import sha256
from math import isfinite
import re

from .training_value import select_unbranched_section

VERSION = 'bot-r1.3-technical-features-v2'
FEATURES = ('color_runs', 'grid_runs', 'local_density', 'high_density_sections',
            'tempo_timeline', 'sustained_load', 'special_notes', 'branch_semantics')
LIMITS = ['notation-only-not-hand-technique', 'not-personal-training-benefit',
          'local-revision-not-Agent-chart-equivalence']


def _selected(text, course):
    from sakura_taiko_core.parser.chart_analysis import normalize_course_name
    lines = [line.split('//', 1)[0].strip() for line in text.splitlines()]
    starts = [i for i, line in enumerate(lines) if re.match(r'^COURSE\s*:', line, re.I)]
    matches = [lines[start:starts[n + 1] if n + 1 < len(starts) else len(lines)]
               for n, start in enumerate(starts)
               if normalize_course_name(lines[start].split(':', 1)[1].strip()) == course]
    if len(matches) != 1:
        raise ValueError('ambiguous_course')
    return lines[:starts[0]], matches[0]


def _positive(text):
    value = float(text)
    if not isfinite(value) or value <= 0:
        raise ValueError('invalid_positive_number')
    return value


def _runs(tokens):
    from sakura_taiko_core.parser.chart_analysis import extract_runs
    return [run for _, _, run in extract_runs(tokens) if len(run) >= 2]


def _describe(runs):
    same = alternate = changes = mixed = 0
    motifs = Counter()
    for run in runs:
        current_same = current_alternate = 1
        for left, right in zip(run, run[1:]):
            current_same = current_same + 1 if left == right else 1
            current_alternate = current_alternate + 1 if left != right else 1
            same = max(same, current_same)
            alternate = max(alternate, current_alternate)
            changes += left != right
        mixed += len(set(run)) > 1
        # Literal tandem repeats, not sticking/hand patterns; maximal repetitions
        # at each offset are retained, so counts intentionally overlap.
        for width in (2, 3, 4):
            for start in range(len(run) - 2 * width + 1):
                motif = run[start:start + width]
                if len(set(motif)) > 1 and run[start + width:start + 2 * width] == motif:
                    motifs[motif] += 1
    return dict(longestRun=max(map(len, runs), default=0),
                longestDonRun=max((len(m[0]) for run in runs for m in re.finditer('o+',run)),default=0),
                longestKatRun=max((len(m[0]) for run in runs for m in re.finditer('x+',run)),default=0),
                longestSameColor=same, longestAlternation=alternate,
                colorChanges=changes, mixedRunCount=mixed,
                longestMixedRun=max((len(r) for r in runs if len(set(r)) > 1), default=0),
                repeatedMotifs=dict(sorted(motifs.items())), runCount=len(runs))


def _timeline(header, selected, section):
    if any(line.startswith('#') for line in header):
        raise ValueError('global_pre_start_command_unsupported')
    bpm_headers = [line.split(':', 1)[1] for line in header
                   if re.match(r'^BPM\s*:', line, re.I)]
    if len(bpm_headers) != 1:
        raise ValueError('initial_bpm_missing_or_ambiguous')
    bpm = _positive(bpm_headers[0])
    start = selected.index('#START')
    end = selected.index('#END')
    if any(line.startswith('#') or re.match(r'^BPM\s*:', line, re.I) for line in selected[:start]):
        raise ValueError('pre_start_timing_override_unsupported')
    digits = ''; commands = []; parsed = []
    measure = (4, 4); now = 0.0; hits = []; tempo = [dict(seconds=0.0, bpm=bpm)]
    ignored = set()

    def submit():
        nonlocal digits, commands, measure, now, bpm
        raw = digits or '0'
        if len(parsed) >= len(section.bars) or raw != section.bars[len(parsed)].raw_digits:
            raise ValueError('core_timing_bar_disagreement')
        by_offset = {}
        for offset, name, arg in commands:
            by_offset.setdefault(offset, []).append((name, arg))
        bar_start = now
        for index in range(len(raw) + 1):
            for name, arg in by_offset.get(index, []):
                if name == 'BPMCHANGE':
                    bpm = _positive(arg); tempo.append(dict(seconds=now, bpm=bpm))
                elif name == 'MEASURE':
                    if index:
                        raise ValueError('mid_bar_measure_unsupported')
                    parts = arg.split('/')
                    if len(parts) != 2 or not all(re.fullmatch(r'\d+', p) for p in parts):
                        raise ValueError('invalid_measure')
                    measure = tuple(map(int, parts))
                    if min(measure) <= 0:
                        raise ValueError('invalid_measure')
                elif name == 'DELAY':
                    delay = float(arg)
                    if not isfinite(delay) or delay < 0:
                        raise ValueError('negative_or_invalid_delay')
                    now += delay
            if index == len(raw):
                break
            if raw[index] in '1234':
                hits.append(now)
            now += 240 * measure[0] / measure[1] / bpm / len(raw)
        core_measure = (section.bars[len(parsed)].measure_a, section.bars[len(parsed)].measure_b)
        count = sum(ch in '1234' for ch in raw)
        parsed.append(dict(bar=len(parsed) + 1, startSeconds=bar_start, endSeconds=now,
                           hitCount=count, notesPerSecond=count / (now - bar_start),
                           measureNumerator=measure[0], measureDenominator=measure[1],
                           measureSource='verified-selected-source-boundary-command-or-default-4/4',
                           coreMeasureMetadataDiffers=measure != core_measure))
        digits = ''; commands = []

    for line in selected[start + 1:end]:
        if not line:
            continue
        if line.startswith('#'):
            name, _, arg = line[1:].partition(' ')
            name = name.upper(); arg = arg.strip()
            if name in ('BPMCHANGE', 'MEASURE', 'DELAY'):
                commands.append((len(digits), name, arg))
            elif name in ('SCROLL', 'GOGOSTART', 'GOGOEND', 'BARLINEON', 'BARLINEOFF'):
                ignored.add(name)
            else:
                raise ValueError('unsupported_timing_command:' + name)
            continue
        if not re.fullmatch('[0-9,]+', line):
            raise ValueError('unsupported_timing_syntax')
        for ch in line:
            if ch == ',':
                submit()
            else:
                digits += ch
    if digits or commands or len(parsed) != len(section.bars):
        raise ValueError('incomplete_timing_parse')
    if not isfinite(now) or now <= 0:
        raise ValueError('invalid_duration')
    return parsed, hits, tempo, sorted(ignored)


def extract_features(raw: bytes, *, canonical_chart_id: str, course: str,
                     expected_level: int, expected_notes: int) -> dict:
    """Extract one explicitly mapped course, never enumerate files or read I/O.

    canonical_chart_id must be a Bot song:<id>:course:<1..5> identity agreeing
    with the requested Core course. Caller supplies authoritative star/combo.
    Structural features use small notes within bars; timed hit density counts
    each 1/2/3/4 once (not roll hits). Time zero is #START, not audio time.
    """
    source = sha256(raw).hexdigest() if isinstance(raw, bytes) else ''
    binding = dict(canonicalChartId=canonical_chart_id,
                   chartRevision=f'bot-local-tja-sha256:{source}:{course}', sourceHash=source)

    def feature(status, value=None, limitations=(), coverage='none'):
        return dict(**binding, extractorVersion=VERSION, status=status, value=value,
                    coverage=coverage, limitations=LIMITS + list(limitations))

    result = dict(status='unknown', binding=binding, extractorVersion=VERSION,
                  features={key: feature('unknown', limitations=['source_unverified']) for key in FEATURES})
    try:
        match = re.fullmatch(r'song:[0-9]+:course:([1-5])', canonical_chart_id)
        names = {'1': 'Easy', '2': 'Normal', '3': 'Hard', '4': 'Oni', '5': 'Edit'}
        if not match or names[match.group(1)] != course:
            raise ValueError('canonical_course_mismatch')
        if (not isinstance(raw, bytes) or not raw or len(raw) > 2 * 1024 * 1024
                or not isinstance(expected_level, int) or isinstance(expected_level, bool)
                or not 1 <= expected_level <= 10 or not isinstance(expected_notes, int)
                or isinstance(expected_notes, bool) or expected_notes <= 0):
            raise ValueError('invalid_source_or_catalog_metadata')
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('cp932')
        header, selected = _selected(text, course)
        # Normalize command case for strict timing, without changing argument text.
        selected = [re.sub(r'^#[A-Za-z]+', lambda m: m[0].upper(), line) for line in selected]
        if any(re.match(r'^#(?:BRANCHSTART|BRANCHEND|LEVELHOLD|N|E|M)(?:\s|$)', line)
               for line in selected):
            raise ValueError('branch_semantics_not_supported')
        for line in selected:
            if re.match(r'^#MEASURE(?:\s|$)', line, re.I):
                value = line.split(maxsplit=1)[1] if len(line.split(maxsplit=1)) == 2 else ''
                if not re.fullmatch(r'[1-9][0-9]*/[1-9][0-9]*', value):
                    raise ValueError('invalid_measure')
                if any(len(part) > 6 for part in value.split('/')):
                    raise ValueError('measure_outside_bounded_parser')
        section = select_unbranched_section(text, course)
        count = sum(ch in '1234' for bar in section.bars for ch in bar.raw_digits)
        if str(section.level) != str(expected_level) or count != expected_notes or not section.bars:
            raise ValueError('catalog_course_level_or_note_count_mismatch')
        if len(section.bars) > 10000:
            raise ValueError('bar_count_limit')
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        result['reason'] = str(exc)
        for key in FEATURES:
            result['features'][key] = feature('unknown', limitations=[str(exc)])
        return result

    from sakura_taiko_core.parser.chart_analysis import sample_bar_by_basegrid
    result.update(status='available', course=course, noteCount=count, barCount=len(section.bars))
    out = result['features']
    literal = [_runs(['o' if ch == '1' else 'x' if ch == '2' else '-'
                      for ch in bar.raw_digits]) for bar in section.bars]
    out['color_runs'] = feature('available', _describe([r for runs in literal for r in runs]),
        ['raw-grid-dependent-use-grid_runs-for-comparison', 'within-bar-only', 'large-notes-interrupt-runs'],
        'all-selected-bars-small-notes')
    timeline = None
    timing_error = None
    try:
        timeline = _timeline(header, selected, section)
    except (ValueError, OverflowError, ZeroDivisionError) as exc:
        timing_error = str(exc)
    has_measure_commands = any(re.match(r'^#MEASURE(?:\s|$)', line, re.I)
                               for line in header + selected)
    # Use Core's sampler with source-verified measures. Core's retained metadata
    # lags one bar after a measure change; it is not authoritative for this
    # adapter. If source timing failed, no changed-measure grid is asserted.
    measure_rows = timeline[0] if timeline else None
    grids = {}
    for grid in (12, 16, 24):
        bars = []
        all_runs = []
        for index, bar in enumerate(section.bars, 1):
            if not timeline and has_measure_commands:
                break
            a = measure_rows[index - 1]['measureNumerator'] if timeline else bar.measure_a
            b = measure_rows[index - 1]['measureDenominator'] if timeline else bar.measure_b
            runs = _runs(sample_bar_by_basegrid(bar.raw_digits, a, b, grid))
            all_runs.extend(runs)
            if runs:
                bars.append(dict(bar=index, measureNumerator=a, measureDenominator=b,
                                 **_describe(runs)))
        grids[str(grid)] = dict(**_describe(all_runs), barsWithRuns=len(bars), bars=bars)
    out['grid_runs'] = feature('available', grids,
        ['strict-Core-grid-sampling', 'within-bar-only', 'grid-observations-not-disjoint',
         'large-notes-interrupt-runs', 'motif-counts-overlap',
         'source-verified-measures-override-Core-retained-metadata'], 'all-selected-bars-small-notes')
    if not timeline and has_measure_commands:
        out['grid_runs'] = feature('unknown', limitations=[timing_error, 'source-measures-unverified'])
    special = Counter(ch for bar in section.bars for ch in bar.raw_digits if ch in '3456789')
    out['special_notes'] = feature('available', dict(symbolCounts=dict(sorted(special.items())),
        rollHitCount=None, balloonRequirements=None, specialGameplaySemantics='unknown'),
        ['symbol-counts-only', 'roll-balloon-duration-and-required-hits-unknown'], 'all-selected-bars-literal-symbols')
    out['branch_semantics'] = feature('available', dict(branchPresent=False, branchSelection='not-applicable'),
        ['branched-charts-rejected', 'no-multiplayer-support'], 'selected-course-only')
    try:
        if timeline is None:
            raise ValueError(timing_error)
        bars, hits, tempo, ignored = timeline
        duration = bars[-1]['endSeconds']
        timing_limits = ['time-relative-to-START-not-audio', 'roll-hits-excluded',
                         'large-notes-count-as-one-hit', 'not-hand-motion-or-physical-load',
                         'source-verified-measures-override-Core-retained-metadata']
        coverage = 'all-selected-course-supported-timing'
        out['tempo_timeline'] = feature('available', dict(durationSeconds=duration, changes=tempo,
            ignoredVisualCommands=ignored,
            measureSource='verified-selected-source-boundary-command-or-default-4/4',
            coreMeasureMetadataDifferenceBars=[bar['bar'] for bar in bars
                                              if bar['coreMeasureMetadataDiffers']]), timing_limits, coverage)
        # Exact half-open, full one-second hit windows. This is a local peak at
        # an explicit resolution, not instantaneous hand speed or roll density.
        peak = None
        if duration >= 1:
            starts = sorted({0.0, duration-1, *(min(hit,duration-1) for hit in hits)})
            count,start = max((bisect_left(hits,t+1)-bisect_left(hits,t),-t) for t in starts)
            peak = dict(startSeconds=-start,endSeconds=-start+1,hitCount=count,notesPerSecond=count)
        out['local_density'] = feature('available', dict(bars=bars,
            meanNotesPerSecond=len(hits) / duration,
            peakOneSecondWindow=peak,
            maxBarNotesPerSecond=max(b['notesPerSecond'] for b in bars)),
            timing_limits + ['bar-average-can-hide-short-bursts','peak-resolution-one-second-full-half-open-window'], coverage)
        threshold = 8.0
        dense = [b for b in bars if b['notesPerSecond'] >= threshold]
        episodes = []
        for bar in dense:
            if episodes and episodes[-1]['lastBar'] + 1 == bar['bar']:
                episodes[-1].update(lastBar=bar['bar'], endSeconds=bar['endSeconds'])
                episodes[-1]['hitCount'] += bar['hitCount']
            else:
                episodes.append(dict(firstBar=bar['bar'], lastBar=bar['bar'], startSeconds=bar['startSeconds'],
                    endSeconds=bar['endSeconds'], hitCount=bar['hitCount']))
        for episode in episodes:
            episode['durationSeconds'] = episode['endSeconds'] - episode['startSeconds']
        dense_seconds = sum(b['endSeconds'] - b['startSeconds'] for b in dense)
        common = dict(thresholdNotesPerSecond=threshold, episodes=episodes,
                      denseDurationFraction=dense_seconds / duration)
        out['high_density_sections'] = feature('available', common,
            timing_limits + ['fixed-8-notes-per-second-descriptive-cut-not-skill-threshold',
                             'whole-bar-average-only'], coverage)
        out['sustained_load'] = feature('available', dict(**common,
            longestSeconds=max((e['durationSeconds'] for e in episodes), default=0.0)),
            timing_limits + ['notation-load-not-physical-stamina', 'whole-bar-average-only'], coverage)
    except (ValueError, OverflowError, ZeroDivisionError) as exc:
        if str(exc) == 'mid_bar_measure_unsupported':
            out['grid_runs'] = feature('unknown', limitations=[str(exc)])
        for key in ('local_density', 'high_density_sections', 'tempo_timeline', 'sustained_load'):
            out[key] = feature('unknown', limitations=[str(exc)])
    return result
