"""Six evidence-backed practice actions from Rating V1 achievement and rhythm."""
from itertools import zip_longest
from typing import NamedTuple, Mapping

from .contracts import ChartContext, EvidenceBundle, ModuleResult, RecommendationAction
from .specialist_profile import LABELS, prepare


INDICATORS = dict(stamina=('平均密度', '平均密度指数'), speed=('瞬间密度', '瞬间密度指数'),
                  rhythm=('叩き分け', '分色处理指数'), complex=('复合处理', '复合处理指数'),
                  big_song=('score', '谱面定数'), accuracy_power=('combo', '音符数'))


class PracticeOption(NamedTuple):
    rank: tuple
    dimension: str
    weak: bool
    fit: dict
    pattern: str
    metrics: dict
    legacy_rank: int | None
    chart: ChartContext
    observation: Mapping
    rhythm_fit: str


def _patterns(chart, dim):
    structure = chart.evidence.get('rhythm') or {}
    if structure.get('eligibleForProfile') is not True:
        return {}, ''
    f = structure.get('features') or {}
    keys = ('ratio12', 'ratio16', 'ratio24', 'run12', 'run16', 'run24', 'mixedLength',
            'transition12To24', 'transition24To12', 'transitionFrequency', 'colorAlternation',
            'localDensity', 'longestSection', 'bpmRange')
    metrics = {k: f[k] for k in keys if isinstance(f.get(k), (int, float))}
    bpm = (chart.evidence.get('feature') or {}).get('bpm')
    metrics['bpm'] = bpm
    notes = []
    if dim == 'stamina' and f.get('longestSection', 0) >= 8:
        notes.append(f"连续段最长 {int(f['longestSection'])} 音")
    if dim == 'speed' and f.get('localDensity', 0) > 0:
        notes.append(f"局部密度最高 {f['localDensity']:.1f} 音/秒")
        if bpm:
            notes.append(f'BPM {bpm}')
    if dim == 'complex' and f.get('colorAlternation', 0) > 0:
        notes.append(f"红蓝交替占 {f['colorAlternation']:.0%}")
    if dim == 'rhythm' and (f.get('transition12To24', 0) or f.get('transition24To12', 0)):
        notes.append('包含 12 分与 24 分切换')
    if dim in ('rhythm', 'accuracy_power', 'big_song', 'complex'):
        runs = [n for n in (12, 16, 24) if f.get(f'ratio{n}', 0) > 0 and f.get(f'run{n}', 0) >= 3]
        if runs:
            notes.append('、'.join(str(n) for n in runs) + ' 分连续音')
    return metrics, '，'.join(notes)


def _dimension_choices(chart, profile, observation):
    """Require personal room to grow and matched workload in Core units."""
    ratios = observation['ratios']
    if observation['accuracy'] == 1 or not ratios or max(ratios.values()) > 1.15:
        return []
    feature = chart.evidence.get('feature') or {}
    choices = []
    for dim, axis in profile['axes'].items():
        metric, label = INDICATORS[dim]
        if not 0.90 <= ratios[dim] <= 1.15 or not feature.get(metric):
            continue
        attainable = observation['demand'][dim]
        observed = observation['actual'].get(dim)
        if observed is None and (chart.chart_id not in profile['legacy'].get(dim, ())
                                 or ratios[dim] > 1.05):
            continue
        # Training at the player's own reference accuracy must improve their
        # observed chart result. Top20 entry potential is a separate signal.
        if axis['capacity'] <= 0 or (observed is not None and attainable <= observed):
            continue
        choices.append((dim, dict(ratio=ratios[dim], current=observed, demand=attainable,
                                  normalizedGap=(attainable-observed)/axis['capacity'] if observed is not None else None,
                                  top20Room=max(0.0, attainable-max(axis['cutoff'], observed if observed is not None else axis['cutoff'])) / axis['capacity'],
                                  chartIndicator=label, value=feature[metric])))
    return choices


def _rank(snapshot, profile, *, use_rhythm):
    options = []
    for chart in snapshot.charts:
        obs = profile.get('observations', {}).get(chart.chart_id)
        if not obs:
            continue
        for dim, fit in _dimension_choices(chart, profile, obs):
            legacy = profile['legacy'].get(dim, ())
            legacy_rank = legacy.index(chart.chart_id) + 1 if chart.chart_id in legacy else None
            weak = dim in profile['weak']
            metrics, pattern = _patterns(chart, dim) if use_rhythm else ({}, '')
            rhythm_fit = (chart.evidence.get('personal_rhythm') or {}).get('status', 'Unknown')
            negative = use_rhythm and rhythm_fit in ('Systematic Underperformance', 'Systematic Overprediction')
            # A replicated local association calls for caution. It cannot label
            # a physical weakness or supply the underlying training goal.
            key = (negative, fit['ratio'] > 1.05, fit['top20Room'] <= 0,
                   not bool(pattern), legacy_rank is None, legacy_rank or 0,
                   not obs['recentPositive'], abs(1-fit['ratio']), -(fit['normalizedGap'] or 0),
                   chart.chart_id, dim)
            options.append(PracticeOption(key, dim, weak, fit, pattern, metrics, legacy_rank, chart, obs, rhythm_fit))
    options.sort(key=lambda option: option.rank)
    selected = []
    families = set()
    # Reserve three distinct songs for weaknesses, then let all supported
    # dimensions compete. Reuse legacy suggestions where the evidence fits.
    # Cover distinct identified axes when a supported exercise exists for each.
    for dim in profile['weak']:
        option = next((item for item in options if item.dimension == dim and item.chart.family not in families), None)
        if option and len(selected) < 3:
            selected.append(option)
            families.add(option.chart.family)
    for weak_only, limit in ((True, 3), (False, 6)):
        for item in options:
            if len(selected) >= limit:
                break
            if (weak_only and not item.weak) or item.chart.family in families:
                continue
            selected.append(item)
            families.add(item.chart.family)
    return selected


def _diff(before, after):
    prior, current = set(before), set(after)
    return dict(overlap=len(prior & current), retained=[x for x in after if x in prior],
                new=[x for x in after if x not in prior], removed=[x for x in before if x not in current])


def _description(item):
    _, dim, weak, fit, pattern, _, legacy_rank, chart, _, _ = item
    return dict(chart=chart.chart_id, title=chart.title, dimension=dim, weak=weak, legacyRank=legacy_rank,
                indicator=fit['chartIndicator'], value=fit['value'], ratio=fit['ratio'], pattern=pattern)


def generate(snapshot):
    profile = snapshot.context.get('specialist') or {}
    if not profile.get('axes'):
        return ModuleResult('specialist', (), dict(weakShortfall=3, shortfall=6, reason='六维有效样本不足'))
    six = _rank(snapshot, profile, use_rhythm=False)
    full = _rank(snapshot, profile, use_rhythm=True)
    actions = []
    for _, dim, weak, fit, pattern, metrics, legacy_rank, chart, obs, rhythm_fit in full:
        label = LABELS[dim]
        axis = profile['axes'][dim]
        area = '相对薄弱维度' if weak else '可提升维度'
        reason = (f'{label}是本次{area}，此谱{fit["chartIndicator"]}为 {fit["value"]}，'
                  f'对应负荷为参考能力的 {fit["ratio"]:.0%}。')
        if pattern:
            reason += pattern + '。'
        summary = f'六维参照取自 {profile["referenceCharts"]} 张谱面'
        if legacy_rank:
            summary += f'，原专项第 {legacy_rank} 位'
        if obs['accuracy'] is None:
            summary += '，此谱尚无个人成绩'
        if obs['recentPositive']:
            summary += '，近两次成绩快照间有进展'
        actions.append(RecommendationAction(
            'specialist', chart.chart_id, 'train_' + dim, f'当前 PB {chart.current_pb}' if chart.current_pb is not None else '尚无 PB 记录',
            '练习' + label, reason, EvidenceBundle('中', summary,
                dict(dimension=dim, weak=weak, fit=fit, normalizedProfileHeadroom=axis['headroom'],
                     legacyRank=legacy_rank, personalRhythm=rhythm_fit, rhythmFeatures=metrics,
                     localScoreContext={k: chart.cohort.local_score.get(k)
                                        for k in ('q25', 'q50', 'q75', 'currentPBPosition')
                                        if chart.cohort.local_score.get(k) is not None},
                     recentImprovement=obs['recentPositive'])),
            weak_dimensions=(dim,) if weak else ()))
    # The original six commands produce per-dimension lists. A balanced six-slot
    # excerpt provides a like-sized comparison; keep the complete original lists.
    seen = set()
    baseline = []
    for row in zip_longest(*(profile['legacy'].get(d, ()) for d in (profile['weak'] or LABELS))):
        for chart_id in row:
            if chart_id is not None and chart_id not in seen and len(baseline) < 6:
                baseline.append(chart_id)
                seen.add(chart_id)
    six_ids = [i.chart.chart_id for i in six]
    full_ids = [a.chart_id for a in actions]
    charts = {c.chart_id: c for c in snapshot.charts}
    original_features = []
    for chart_id in baseline:
        dims = [dim for dim in profile['legacy'] if chart_id in profile['legacy'][dim]]
        chart = charts.get(chart_id)
        feature = (chart.evidence.get('feature') or {}) if chart else {}
        original_features.append(dict(chart=chart_id, title=chart.title if chart else None,
                                      dimensions=dims, weak=[d for d in dims if d in profile['weak']],
                                      supportedIndicators={INDICATORS[d][1]: feature[INDICATORS[d][0]]
                                                           for d in dims if INDICATORS[d][0] in feature},
                                      eligibleChart=bool(chart)))
    comparison = dict(legacy=baseline, legacyFeatures=original_features, sixDimension=six_ids, sixDimensionRhythm=full_ids,
                      legacyByDimension=profile['legacy'], legacySource=profile['legacySource'],
                      sixFeatures=[_description(i) for i in six], rhythmFeatures=[_description(i) for i in full],
                      legacyToSix=_diff(baseline, six_ids), sixToRhythm=_diff(six_ids, full_ids),
                      legacyToRhythm=_diff(baseline, full_ids))
    legacy_union = list(dict.fromkeys(cid for ranked in profile['legacy'].values() for cid in ranked))
    comparison.update(fullLegacyToSix=_diff(legacy_union, six_ids),
                      fullLegacyToRhythm=_diff(legacy_union, full_ids))
    weak_count = sum(bool(a.weak_dimensions) for a in actions)
    return ModuleResult('specialist', tuple(actions), dict(
        weakDimensions=profile['weak'], weakCount=weak_count, weakShortfall=max(0, 3-weak_count),
        shortfall=6-len(actions), profile=profile['axes'], comparison=comparison,
        recentObservedImprovements=profile['recentObservedImprovements'],
        recentSemantics='Positive PB changes between supplied recent Publication observations only'))
