"""Joint selection over the native single-axis recommenders and deep training goals."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from sakura_taiko_core.recommendation import candidates as v1
from taiko_bot import dimension_recommendation as v2

from .contracts import EvidenceBundle, RecommendationAction
from .crown import _count
from .inputs import action_row, stamp
from .precision_fit import structure_issues
from .r3_special_inputs import bound, prepare, rating_config, reference
from .specialist_p2_profile import PROFILE, V2_AXES
from .specialist_structural_fit import structure_reason

SOURCES = {'S0': ('deep',), 'S1': ('v1',), 'S2': ('v2',), 'S3': ('v1', 'v2'),
           'S4': ('deep', 'v1', 'v2'), 'S5': ('deep', 'v1', 'v2')}
V1_LABELS = dict(stamina='体力', speed='高速处理', accuracy_power='精度力', rhythm='节奏处理', complex='复合处理')


def _structure(entry, axis):
    if axis == 'accuracy_power':
        if not structure_issues(entry['timing']):
            return '重复且稳定的音型覆盖全谱，尾段也可用于练习精度。'
    else:
        stimulus = entry.get('stimulus', {})
        burst = entry.get('burst', {})
        if (stimulus.get('status') == 'available' and stimulus.get('source_hash') == entry['sourceHash']
                and stimulus.get('chart_id') == entry['id'] and burst.get('sourceHash') == entry['sourceHash']):
            return structure_reason(entry, axis)
    return None


def _v1_references(stats, axis, model, table, index, families, records, as_of):
    # Core's comprehensive accuracy curve is exactly zero at/below .75.
    # A difficult song merely attempted there does not establish its difficulty as reachable.
    capable = [r for r in stats if r.rating > 0 and getattr(r, axis) > 0 and r.accuracy > .75]
    ref = reference(capable, axis, families, records, as_of)
    if ref:
        top = sorted(capable, key=lambda r: -getattr(r, axis))[:20]
        ref['overallReference'] = median(v1._get_song_indicator_value(
            model[r.song_id, r.level], 'rating', table) for r in top)
        ref['courseLimits'] = {}
        for level in ref['courses']:
            entries = [index[f'song:{r.song_id}:course:{level}'] for r in top if r.level == level]
            ref['courseLimits'][str(level)] = dict(stars=median(e['stars'] for e in entries),
                peak=median(e['timing']['whole']['peak4sHz'] for e in entries))
    return capable, ref


def _single(source, source_rows, ref, axis, label, charts, index, history, inputs, families):
    if not ref:
        return []
    legacy_kind = 'train_' + axis
    kind = 'train_high_speed_processing' if source == 'v1' and axis == 'speed' else legacy_kind
    results = []
    for rank, row in enumerate(source_rows, 1):
        song, level = row['song_id'], row['level']
        key = song, level
        cid = f'song:{song}:course:{level}'
        if key not in inputs.available or cid not in charts or level not in ref['courses']:
            continue
        chart, entry = charts[cid], index[cid]
        if source == 'v2' and inputs.dataset.song_map[key].total_notes != entry['notes']:
            continue
        if row['is_unplayed'] and (families.get(song, song), level) in inputs.observed:
            continue
        if not row['is_unplayed'] and key not in inputs.records:
            continue
        if source == 'v1' and (not row['is_in_strict_range'] or
                (not row['is_unplayed'] and row['accuracy'] >= ref['medianAccuracy'])):
            continue
        if any(h['kind'] in (kind, legacy_kind) and h['status'] == 'REJECT' for h in history.get(cid, ())):
            continue
        load = 1 + row['indicator_deviation_percent']
        if ref['families'] < 5 and (load > 1 or ref['accuracyMAD'] > .08):
            continue
        overall = row.get('overall_ratio')
        if source == 'v1':
            if ref['overallReference'] <= 0:
                continue
            overall = row['rating_indicator'] / ref['overallReference']
            limits = ref['courseLimits'][str(level)]
            if ref['families'] < 5 and (overall > 1 or entry['stars'] > limits['stars']
                                         or entry['timing']['whole']['peak4sHz'] > limits['peak']):
                continue
        structure = _structure(entry, axis)
        if not structure:
            continue
        stage = '巩固' if load <= 1 else '进阶'
        reason = (f"按 {ref['families']} 个曲族的{label}实绩匹配，"
                  f"本谱该项需求是个人参考的 {load:.0%}。{structure}")
        fit = dict(stage=stage, load=load, demand=row['song_indicator'], evidence=reason)
        play_state = 'unknown'
        if not row['is_unplayed']:
            play_state = 'played' if (_count(inputs.records[key], 'stage_cnt') or 0) > 0 else 'recorded'
        details = dict(model='single-axis-r3', dimension=axis, originalDimension=label,
                       algorithm=source, algorithmVersion=PROFILE if source == 'v2' else 'recommend-center-20261010',
                       sourceHash=entry['sourceHash'], personalReference=ref, fit=fit,
                       overallLoad=overall, overallIndicator=row.get('rating_indicator'),
                       originalRank=rank, originalScore=row['recommend_score'], referenceIndicator=row['reference_indicator'],
                       playState=play_state,
                       evidenceType='same-chart' if not row['is_unplayed'] else 'same-course-reference')
        if ref['validUntil'] is not None:
            details['evidenceValidUntil'] = ref['validUntil']
        action = RecommendationAction('specialist', cid, kind,
                                      '本谱有成绩记录' if not row['is_unplayed'] else '本次快照无对应实绩',
                                      '练习' + label + ' · ' + stage, reason,
                                      EvidenceBundle(ref['confidence'], '按个人单维参考表现匹配的专项练习', details))
        results.append(action_row(chart, action))
    return results


def _recall(sources, inputs, songs, snapshot, charts, index, families, history, diagnostics):
    result = {}
    records = list(inputs.records.values())
    available = {key for key in inputs.available if key[1] in (4, 5)}
    if 'v1' in sources and records and inputs.available:
        path = Path(songs) / 'rating_structured_with_ids.json'
        cfg = rating_config(path, stamp(path))
        # Bind both references and returned charts to the scoring model's note total.
        model = {(int(r['id']), int(r['level'])): r for r in cfg['songs'].values()
                 if str(r.get('id', '')).isdecimal() and str(r.get('level', '')).isdecimal()}
        valid = {k for k in inputs.available if k in model and
                 str(model[k].get('combo')) == str(index[f'song:{k[0]}:course:{k[1]}']['notes'])}
        stats, catalog, table = v1.build_all_stats_from_records(
            [r for k, r in inputs.records.items() if k in valid], cfg, default_ids=families)
        v1_available = inputs.available & valid
        for axis, label in V1_LABELS.items():
            capable, refs = _v1_references(stats, axis, model, table, index, families, inputs.records, snapshot.as_of)
            if refs and v1_available:
                rows = v1.recommend_songs(capable, catalog, table, axis, 50, default_ids=families,
                                          cn_available_chart_keys=v1_available)
                if diagnostics is not None:
                    diagnostics['v1', axis] = len(rows)
                result['v1', axis] = _single('v1', rows, refs, axis, label, charts, index, history, inputs, families)
    if 'v2' in sources and inputs.stats and available:
        for axis, (label, attr) in V2_AXES.items():
            refs = reference(inputs.stats, attr, families, inputs.records, snapshot.as_of)
            pool = v2.candidates(records, inputs.dataset.song_map, available, families, PROFILE, label,
                                 results=inputs.stats)
            rows = v2.select(pool, 50, v2.window_for(label)).rows
            if diagnostics is not None:
                diagnostics['v2', axis] = len(rows)
            result['v2', axis] = _single('v2', rows, refs, axis, label, charts, index, history, inputs, families)
    return result


def _explore(charts, index, current, ambiguous):
    observed = [c for c in charts.values() if c.record and c.current_pb and bound(index[c.chart_id])]
    # Match a returning player's actual course and density when personal ratings are unavailable.
    familiar = {}
    for course in {c.course for c in observed}:
        samples = [c for c in observed if c.course == course]
        familiar[course] = (median(c.stars for c in samples),
                            median(index[c.chart_id]['timing']['whole']['peak4sHz'] for c in samples))
    if (current.get('_r3InputRows', len(current['songs'])) or ambiguous) and not familiar:
        return []
    options = []
    for cid, c in charts.items():
        entry = index[cid]
        if cid in ambiguous or c.record or not bound(entry):
            continue
        timing, whole = entry['timing'], entry['timing']['whole']
        if timing['practiceBars'] < 4 or whole['stable'] < .50:
            continue
        if familiar:
            if c.course not in familiar:
                continue
            stars, peak = familiar[c.course]
            if not stars - 1 <= c.stars <= stars or whole['peak4sHz'] > peak:
                continue
        elif c.course != 1 or c.stars not in (1, 2) or whole['peak4sHz'] > 4:
            continue
        axis = 'complex' if _structure(entry, 'complex') else 'rhythm'
        label = '基础复合' if axis == 'complex' else '基础节奏'
        reason = f"有 {timing['practiceBars']} 个可练小节，稳定音型覆盖 {whole['stable']:.0%}。"
        details = dict(model='public-foundation-r3', dimension=axis, sourceHash=entry['sourceHash'],
                       playState='unknown', fit=dict(evidence=reason), algorithm='public', personalized=False)
        action = RecommendationAction('specialist', cid, 'explore_chart', '谱面基础练习',
                                     '练习' + label, reason, EvidenceBundle('有限', '按谱面结构选取的基础练习', details))
        options.append(((abs(c.stars-stars) if familiar else c.stars, whole['peak4sHz'], -whole['stable'], cid),
                        c, action))
    used, out = set(), []
    for _, chart, action in sorted(options, key=lambda option: option[0]):
        if chart.family not in used:
            out.append(action_row(chart, action))
            used.add(chart.family)
            if len(out) == 24:
                break
    return out


def _fuse(groups):
    # Quota follows qualified sources and axes, so adding many near ties cannot dominate a page.
    used, selected = set(), []
    counts, axes, history = Counter(), Counter(), Counter()
    def played(action):
        d = action['evidence']['details']
        return d.get('evidenceType') == 'same-chart' or d.get('fit', {}).get('source') == 'direct'

    offers = [(source, axis, i, row) for (source, axis), rows in groups.items() for i, row in enumerate(rows)]
    while offers and len(selected) < 24:
        source, axis, _, row = min(offers, key=lambda v: (
            counts[v[0]], axes[v[1]], not bool(v[3]['weak_dimensions']),
            v[3]['evidence']['confidence'] == '有限', history[played(v[3])], v[2], v[0], v[3]['chart_id']))
        cid = row['chart_id']
        variants = [other for other in offers if other[3]['chart_id'] == cid]
        details = dict(row['evidence']['details'], algorithm=source,
                       alternativeGoals=[dict(source=s, dimension=a, goal=r['goal'], reason=r['reason'],
                                              evidence=r['evidence']['details']) for s,a,_,r in variants if r is not row])
        expiries = [candidate['evidence']['details']['evidenceValidUntil'] for _, _, _, candidate in variants
                    if candidate['evidence']['details'].get('evidenceValidUntil')]
        if expiries:
            details['evidenceValidUntil'] = min(expiries)
        selected.append(dict(row, evidence=dict(row['evidence'], details=details)))
        used.add(row['family'])
        history[played(row)] += 1
        counts[source] += 1
        axes[axis] += 1
        offers = [v for v in offers if v[3]['family'] not in used]
    return selected


def generate(snapshot, current, songs, index, profile, families, descriptor, ambiguous, deep_actions, *, arm='S5', diagnostics=None):
    sources = SOURCES[arm]
    charts = {c.chart_id: c for c in snapshot.charts}
    groups = defaultdict(list)
    if 'deep' in sources:
        for action in deep_actions:
            groups['deep', action['evidence']['details']['dimension']].append(action)
    retrieval = {} if diagnostics is not None else None
    if current['songs'] and any(source != 'deep' for source in sources):
        inputs = profile[3].get('singleAxisInputs') or prepare(current, songs, index, families, ambiguous)
        groups.update(_recall(sources, inputs, songs, snapshot, charts, index, families, descriptor.get('history', {}), retrieval))
    if diagnostics is not None:
        diagnostics['shortlisted'] = {s+':'+a: n for (s,a),n in retrieval.items()}
        diagnostics['qualified'] = {s+':'+a: len(v) for (s,a),v in groups.items()}
        diagnostics['qualifiedFamilies'] = {s:{v['family'] for (src, _), rows in groups.items() if src == s
                                                 for v in rows} for s in sources}
    if arm == 'S0':
        return list(deep_actions)
    selected = _fuse(groups)
    if not selected and arm == 'S5':
        return _explore(charts, index, current, ambiguous)
    return selected
