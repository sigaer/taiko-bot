"""Comparable within-axis achievement gaps for the two native Rating profiles."""
from pathlib import Path
from .inputs import read_constants
from statistics import median, fmean

from .specialist_profile import LABELS, prepare as prepare_v1


V2_AXES = dict(stamina=('体力','stamina_rt'), speed=('手速','handspeed_rt'),
               burst=('爆发','burst_rt'), accuracy_power=('精度','accuracy_rt'),
               rhythm=('节奏','rhythm_rt'), complex=('复合','complex_rt'))
PROFILE = 'v2-center-20261010'


def center_gaps(axes, official, labels):
    gaps = [axis['headroom'] for axis in axes.values()]
    if not gaps:
        return {}
    midpoint = median(gaps)
    return {dim: dict(axis, officialProfile=official.get(labels[dim]), nativeLabel=labels[dim],
                      relativeDeficit=axis['headroom'] - midpoint)
            for dim, axis in axes.items()}


def diagnose(v1_axes, v2_axes):
    """Dimensionless top-20 headroom relative to that model's own axis median."""
    result = {}
    for dim, label in {**LABELS, 'burst':'爆发'}.items():
        v1, v2 = v1_axes.get(dim), v2_axes.get(dim)
        valid = [v for v in (v1,v2) if v and v['coverage'] >= 20]
        gaps = [v['relativeDeficit'] for v in valid]
        # ±1 percentage point is a deliberately unresolved tie band. A mirrored
        # discrepancy is shown as disputed rather than averaged into a weakness.
        positive = any(g >= .01 for g in gaps)
        opposed = positive and any(g <= -.01 for g in gaps)
        confirmed = positive and not opposed
        if opposed:
            explanation = '两版同轴相对缺口方向相反；完整记录分歧，暂缓弱项认定。'
        elif not v2 and dim == 'big_song':
            explanation = '大歌力沿用 V1 定义。V2 六维将该位置用于爆发；综合 Rating 只提供整体负荷旁证。'
        elif not v1 and dim == 'burst':
            explanation = 'V2 将爆发和手速分轴计算；V1 没有独立爆发轴。'
        elif len(valid) < 2:
            explanation = '另一版本同轴有效成绩样本不足。'
        elif all(g >= .01 for g in gaps):
            explanation = '两版在各自六轴内均显示较大的归一化缺口。'
        elif positive:
            explanation = '一版显示较大缺口，另一版在近似持平区内；保留单侧支持与定数权重差异。'
        else:
            explanation = '相对缺口未形成一致的薄弱证据。'
        result[dim] = dict(label=label,v1=v1,v2=v2,confirmed=confirmed,
                           relativeDeficit=fmean(gaps) if gaps else None,
                           confidence='高' if confirmed and len(gaps)==2 and min(gaps)>=.01 else
                                      '中' if confirmed else '有分歧' if opposed else '有限',
                           supportingPerformance={key:dict(coverage=v['coverage'], top20=v['top20'],
                               recentImprovedTop20=v['recentImprovedTop20']) for key,v in (('v1',v1),('v2',v2)) if v},
                           explanation=explanation)
    return result


def _v2_profile(current, v2_csv, charts, defaults, recent, *, include_reached_complex=False, prepared=None):
    from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
    from sakura_taiko_core.rating import v2
    from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
    if prepared is not None:
        dataset, stats = prepared.dataset, prepared.stats
    else:
        dataset = parse_v2_dataset_csv(read_constants(Path(v2_csv)),loaded_at_monotonic=0)
        stats = compute_all_v2_from_userdata_records(current['songs'], song_map=dataset.song_map,
                                                      profile=PROFILE, default_ids=defaults)
    # Native Top20 below the compensation threshold is exactly weighted A.
    # Above it use Core's full-score reference on the published constants index.
    # Avoid evaluating that complete reference when the player's axes cannot use it.
    raw_top={d:sorted((getattr(s,attr) for s in stats),reverse=True)[:20]
             for d,(_,attr) in V2_AXES.items()}
    overall_top = sorted((s.AI_rating for s in stats), reverse=True)[:20]
    if all(v2._weighted_average(scores,v2.WEIGHTS_B)<14 for scores in (*raw_top.values(), overall_top)):
        official={V2_AXES[d][0]:v2._weighted_average(scores,v2.WEIGHTS_A) for d,scores in raw_top.items()}
        overall = v2._weighted_average(overall_top, v2.WEIGHTS_A)
    else:
        refs=v2._calc_full_score_refs_for_snapshot(dataset.revision,tuple(dataset.song_map.values()),PROFILE)
        official=v2.compute_dim_topN_means_v2(stats,full_score_refs=refs)
        overall = v2.aggregate_topN_value_v2(stats, 'AI_rating', 20, full_score_refs=refs)
    reference = sorted(stats, key=lambda s:s.AI_rating, reverse=True)[:20]
    extra = {'singleAxisInputs': prepared} if prepared is not None else {}
    if len(reference)<20:
        return {}, {}, {}, dict(revision=dataset.revision, official=official, ratingV2=overall, **extra)
    reference_accuracy = median(s.accuracy for s in reference)
    reference_bad = median(s.bad_rate for s in reference)
    stat_map = {(s.song_id,s.level):s for s in stats}
    rows, families = {}, {}
    for chart in charts:
        _, song, _, course = chart.chart_id.split(':')
        key = (int(song),int(course))
        model = dataset.song_map.get(key)
        if not model or model.total_notes <= 0 or min(model.main_constant, model.sub_constant_1,
                model.sub_constant_2, model.stamina, model.handspeed, model.burst, model.rhythm, model.complex)<=0:
            continue
        model_at = v2._calculate_v2_from_chart(model, accuracy_per=reference_accuracy, bad_per=reference_bad, profile=PROFILE)
        full = v2._calculate_v2_from_chart(model, accuracy_per=1, bad_per=0, profile=PROFILE)
        actual = stat_map.get(key)
        def values(stat):
            return {k:getattr(stat,attr) for k,(_,attr) in V2_AXES.items()} if stat else {}
        rows[chart.chart_id]=dict(demand=values(model_at),maximum=values(full),actual=values(actual),
                                  overallDemand=model_at.AI_rating, totalNotes=model.total_notes, played=bool(chart.record),
                                  constants=dict(speed=model.handspeed,burst=model.burst,stamina=model.stamina,
                                                 rhythm=model.rhythm,complex=model.complex),
                                  accuracy=actual.accuracy if actual else None)
        if actual and (chart.family,chart.course) not in families:
            families[chart.family,chart.course] = chart.chart_id
        elif actual and actual.accuracy > rows[families[chart.family,chart.course]]['accuracy']:
            families[chart.family,chart.course] = chart.chart_id
    axes = {}
    ids = list(families.values())
    if len(ids)>=20:
        for dim in V2_AXES:
            top = sorted(ids,key=lambda c:-rows[c]['actual'][dim])[:20]
            possible = sorted((rows[c]['maximum'][dim] for c in ids),reverse=True)[:20]
            capacity=fmean(rows[c]['actual'][dim] for c in top)
            if capacity<=0 or not min(possible)>0:
                continue
            axes[dim]=dict(capacity=capacity, possible=fmean(possible),
                           cutoff=rows[top[-1]]['actual'][dim], top20=top, coverage=len(ids),
                           recentImprovedTop20=sum(c in recent for c in top),
                           headroom=max(0,1-capacity/fmean(possible)))
        for row in rows.values():
            row['ratios']={d:row['demand'][d]/axis['capacity'] for d,axis in axes.items()}
    ranked={}
    for dim in axes:
        ids = [cid for cid, row in rows.items() if .78 <= row['ratios'][dim] <= 1.10
               and (not row['played'] or row['actual'] and (row['demand'][dim] > row['actual'][dim]
                    or (include_reached_complex and dim=='complex')))]
        ranked[dim]=sorted(ids,key=lambda cid:(abs(1-rows[cid]['ratios'][dim]),cid))
    return center_gaps(axes,official,{d:p[0] for d,p in V2_AXES.items()}),rows,ranked,dict(
        revision=dataset.revision, official=official, ratingV2=overall, nativeProfile=PROFILE, nativeResultCount=len(stats),
        referenceAccuracy=reference_accuracy, referenceBadRate=reference_bad,
        **extra, specialist='原生 V2 单谱六轴，以个人 Top20 实绩建立逐轴练习需求检索；手速与爆发独立。')


def profiles(current, rating_path, v2_csv, charts, legacy, changes):
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc
    from sakura_taiko_core.rating.v1 import compute_dim_topN_means
    rating_path=Path(rating_path)
    base = prepare_v1(current,rating_path,charts,recent_changes=changes,legacy_by_dimension=legacy)
    official=compute_dim_topN_means(calc.compute_all_from_userdata_records(current['songs'],rating_path))
    axes1=center_gaps(base['axes'],official,LABELS)
    defaults,_=calc.identity_inputs(rating_path.with_name('song_data.json'))
    recent={r['canonicalChartId'] for r in changes if (r.get('pbDelta') or 0)>0}
    axes2, observations2, ranks2, meta=_v2_profile(current,v2_csv,charts,defaults,recent)
    return base, observations2, ranks2, diagnose(axes1,axes2), dict(
        v1=dict(official=official, referenceAccuracy=base['referenceAccuracy'],
                specialist='现有 Rating V1 六个专项的独立原榜'), v2=meta)
