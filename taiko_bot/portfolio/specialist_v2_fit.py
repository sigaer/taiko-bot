"""Native V2 dimension fit on the player's normalized load and a bound chart timeline."""
from .crown import _count
from .practice_structure_limits import SPEED_TRAINING

PHYSICAL = ('stamina','speed','burst','rhythm','complex')


PRACTICE_FLOOR = .82


def precision_mix_coverage(broad, whole):
    # The union of rapid mixed playing and non-recurring timing/colour patterns
    # is bounded by the sum of their shares. They may overlap. Broad mixed
    # coverage alone includes predictable, non-rapid patterns.
    rapid=whole['competing']['complex']
    nonrecurring=1-whole['repeat']
    upper=max(rapid,min(broad,rapid+nonrecurring))
    return dict(broad=broad,rapid=rapid,nonrecurring=nonrecurring,upper=upper)


def fit(chart, axis, rating, structure, bursts, histories, *, precision_transfer=None, precision_timing=None,
        include_reached_complex=False):
    past=[r for r in histories if r['kind']=='train_'+axis]
    reasons=[]
    result=dict(eligible=False,reasons=reasons,previous=past[-1]['status'] if past else None)
    if result['previous']=='REJECT':
        reasons.append('Owner 已拒绝相同谱面与练习方向')
    if not rating or not (set(PHYSICAL)|{'accuracy_power'}).issubset(rating.get('ratios',{})):
        reasons.append('缺少该维度的原生 V2 需求或个人能力参照')
        return result
    loads=rating['ratios']
    load=loads[axis]
    actual=rating['actual'].get(axis)
    target=rating['demand'][axis]
    if not .80<=load<=1.065:
        reasons.append('V2 专项需求超出本轮练习区间')
    rehearsal_allowed = include_reached_complex and axis=='complex'
    if chart.record and (actual is None or (actual>=target and not rehearsal_allowed)):
        reasons.append('当前单谱表现缺少可核验的专项提升空间')
    if actual is not None and axis in ('speed','burst') and actual<PRACTICE_FLOOR*target:
        reasons.append('近期可用实绩与该谱速度练习需求差距过大')
    if any(v>1.12 for k,v in loads.items() if k!=axis):
        reasons.append('其他维度负荷超出当前练习能力')
    result.update(load=load,actual=actual,target=target,stage='巩固' if load<.93 else '进阶' if load<=1.015 else '挑战')
    if not (structure and structure.get('status')=='available' and structure.get('chart_id')==chart.chart_id
            and structure.get('source_hash') and structure['source_hash']==chart.evidence['rhythm']['sourceHash']):
        reasons.append('缺少绑定此谱的已核验时序，无法判断训练是否集中')
        return result
    dims=structure['dimensions']
    if set(dims)!={'speed','stamina','rhythm','complex'}:
        reasons.append('结构证据缺项')
        return result
    if axis=='accuracy_power':
        # Precision needs actual timing errors on a controllable chart. A maximum
        # accuracy rating or a high note count is never used as a selection feature.
        counts=[_count(chart.record,k) for k in ('good_cnt','ok_cnt','ng_cnt')]
        if precision_transfer is not None and not chart.record and actual is None:
            result['evidence']=precision_transfer
        elif None in counts or sum(counts)!=rating['totalNotes'] or actual is None:
            reasons.append('精度训练缺少完整实绩判定')
        else:
            _,ok,ng=counts
            total=rating['totalNotes']
            if ok<4 or ok<8*ng or ng/total>.005:
                reasons.append('实际失误未集中于可改善的可判定')
            result['evidence']=f"记录为 {ok} 个可、{ng} 个不可；五个技术维度最高负荷为个人能力的 {max(loads[d] for d in PHYSICAL):.0%}。"
        if 'evidence' in result:
            competing=[loads[d] for d in PHYSICAL]
            if max(competing)>1.02 or sum(v>=.93 for v in competing)>=2:
                reasons.append('多个技术维度接近能力上限，适合综合推分')
            coverage=[v['coverage'] for d,v in dims.items() if d!='complex' and v['supported']]
            broad=dims['complex']['coverage'] if dims['complex']['supported'] else 0
            if precision_timing is None:
                coverage.append(broad)
            elif (precision_timing.get('sourceHash')!=structure['source_hash']
                  or precision_timing.get('notes')!=rating['totalNotes']):
                reasons.append('精度时序未与本谱来源和音符数匹配')
            else:
                mix=precision_mix_coverage(broad,precision_timing['whole'])
                result['precisionMix']=mix
                coverage.append(mix['upper'])
            if sum(v>=.35 for v in coverage)>=2 or max(coverage,default=0)>.65:
                reasons.append('技术段覆盖过重，无法独立练精度')
    elif axis=='burst':
        if not bursts or bursts.get('sourceHash')!=structure['source_hash'] or not bursts['supported']:
            reasons.append('缺少分布在不同小节、带恢复的重复短爆发')
        else:
            result['evidence']=(f"有 {bursts['count']} 组短爆发，分布在 {bursts['bars']} 个起始小节，"
                                f"每组时长中位数 {bursts['medianSeconds']:.2f} 秒，最长 {bursts['maxHits']} 音。")
        if rating['constants']['burst']<=rating['constants']['speed'] or loads['speed']>1.04:
            reasons.append('原生爆发定数或持续手速负荷不支持集中练短爆发')
        if dims['speed']['coverage']>.30:
            reasons.append('持续高速占比过大，短爆发不够集中')
    else:
        stimulus=dims[axis]
        if not stimulus['supported']:
            reasons.append('目标维度缺少足够集中的已核验区段')
        result['evidence']=stimulus['description']
        if axis=='speed':
            if (stimulus['coverage']<SPEED_TRAINING['coverage']
                    or stimulus['metrics']['longestSectionSeconds']<SPEED_TRAINING['longest']):
                reasons.append('持续手速的时长或覆盖不足')
            if rating['constants']['burst']>1.18*rating['constants']['speed']:
                reasons.append('V2 谱面以局部爆发为主，持续手速不够集中')
        other=[s['coverage'] for d,s in dims.items() if d!=axis and s['supported']]
        if sum(v>=max(.4,stimulus['coverage']*1.6,stimulus['coverage']+.15) for v in other)>=2:
            reasons.append('两项其他专项主导演奏时长')
    if axis in ('speed','burst') and 'evidence' in result:
        result['evidence']+=f" V2 谱面手速 {rating['constants']['speed']:.2f}、爆发 {rating['constants']['burst']:.2f}。"
    result['eligible']=not reasons
    return result
