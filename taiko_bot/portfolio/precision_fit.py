"""Whole-chart precision practice on a frozen native V2 profile and complete judgement evidence."""
import gzip
import json
from itertools import groupby
from math import inf, nextafter
from operator import attrgetter
from typing import NamedTuple
from .crown import _count
from .specialist_v2_fit import PHYSICAL,fit
from .precision_timeline import analyze
from .practice_structure_limits import PRECISION


def measure_pool(path,refs):
    """Match only requested archived timelines. A duplicate or malformed chart invalidates just that chart."""
    measured={}
    errors={}
    seen=set()
    with gzip.open(path,'rt',encoding='utf-8') as stream:
        for line in stream:
            try:
                sequence=json.loads(line)
            except ValueError:
                continue
            if not isinstance(sequence,dict):
                continue
            cid=sequence.get('canonicalChartId')
            if not isinstance(cid,str) or cid not in refs:
                continue
            if cid in seen:
                measured.pop(cid,None)
                errors[cid]='同一谱面有多条时序，来源不唯一'
                continue
            seen.add(cid)
            source,total=refs[cid]
            try:
                measured[cid]=analyze(sequence,cid,source,total)
            except (TypeError,KeyError,ValueError,ArithmeticError,IndexError):
                errors[cid]='时序身份、音符数或间隔完整性校验未通过'
    return measured,errors


def structure_issues(m):
    w,q,b=m['whole'],m['lastQuarter'],m['lastFourBars']
    issues=[]
    if w['stable']*w['seconds']<PRECISION['seconds'] or m['practiceBars']<PRECISION['bars']:
        issues.append('全谱稳定练习时长不足 20 秒或不足四个独立小节')
    if w['stable']<PRECISION['stable'] or w['repeat']<PRECISION['repeat'] or m['patternStability']<PRECISION['pattern']:
        issues.append('全曲重复且可稳定练习的音型覆盖不足')
    if min(x['stable'] for x in m['quarters'])<PRECISION['quarter']:
        issues.append('至少一个演奏四分段缺少持续的稳定练习')
    for section,label in [(q,'最后四分之一'),(b,'末四个演奏小节')]:
        c=section['competing']
        if (section['stable']<PRECISION['tail'] or section['dominantLoad']>.40 or c['speed']>.35 or c['burst']>.20
                or c['complex']>.36 or c['rhythm']>.35 or (c['stamina']>.80 and section['peak4sHz']>=10)):
            issues.append(label+'存在过密技术段、过多转换或稳定音型不足')
        if section.get('gridChangesPer100',0)>15 and section['competing']['rhythm']>.20:
            issues.append(label+'节奏频繁切换')
    if m['timingChanges'] and q.get('bpmMax',0)>1.35*q.get('bpmMin',1) and q['stable']<.70:
        issues.append('后段速度变化伴随练习音型明显改变')
    if (q.get('median2sHz',0)>1.5*max(w.get('median2sHz',0),1) and q['dominantLoad']>.25):
        issues.append('后段局部密度跃升且技术负荷集中')
    for region in [m['lastTechnical'],*m['latePhrases']]:
        if region:
            c=region['competing']
            if (region['seconds']>=3.5 and (c['speed']>=.65 or c['complex']>=.65 or c['burst']>=.30)
                    or region['seconds']>=2 and c['rhythm']>=.50 and (
                        region['peak4sHz']>=10 or region['gridChangesPer100']>=20)):
                issues.append('最后主要技术段或尾段局部由手速、爆发、节奏或高速复合主导')
                break
    return issues


def evaluate(chart,profile,rating,structure,timeline,history):
    axis='accuracy_power'
    base=fit(chart,axis,rating,structure,None,history)
    reasons=list(base['reasons'])
    denied=any(r['kind']=='train_accuracy_power' and r['status']=='REJECT' for r in history)
    if denied and not any('Owner' in r for r in reasons):
        reasons.append('保留历史同谱精度拒绝')
    if not profile or profile.get('coverage',0)<20 or profile.get('relativeDeficit',0)<.01:
        reasons.append('当前 V2 画像没有独立精度弱项证据')
    counts={k:_count(chart.record,k+'_cnt') for k in ('good','ok','ng')}
    if not timeline:
        reasons.append('缺少可核验的完整时序')
    elif (timeline['sourceHash']!=chart.evidence['rhythm']['sourceHash'] or not rating
          or timeline['notes']!=rating['totalNotes'] or None in counts.values() or sum(counts.values())!=timeline['notes']):
        reasons.append('成绩判定、谱面来源或音符数不一致')
    else:
        reasons+=structure_issues(timeline)
    return dict(eligible=not reasons,reasons=reasons,judgements=counts,profile=profile,
                demand=base.get('target'),actual=base.get('actual'),load=base.get('load'),stage=base.get('stage'),
                otherLoads={k:rating['ratios'][k] for k in PHYSICAL if k in (rating or {}).get('ratios',{})},
                timeline=timeline)


# Coverage is stored as a fraction of active playing time (0.001 = 0.1 percentage points).
PRECISION_COVERAGE_BAND = 0.001


class PrecisionRankKey(NamedTuple):
    secondary_demand: bool
    challenge: bool
    negative_whole_stability: float
    negative_pattern_stability: float
    negative_weakest_quarter: float
    negative_closing_stability: float
    max_other_load: float
    miss_rate: float
    load_distance: float
    chart_id: str


def rank_key(item, *, miss_rate=None):
    cid, row = item
    timeline = row['timeline']
    if miss_rate is None:
        miss_rate = row['judgements']['ng'] / timeline['notes']
    other_load = max(row['otherLoads'].values())
    return PrecisionRankKey(
        row['load'] < other_load, row['stage'] == '挑战', -timeline['whole']['stable'],
        -timeline['patternStability'], -min(q['stable'] for q in timeline['quarters']),
        -min(timeline['lastQuarter']['stable'], timeline['lastFourBars']['stable']),
        other_load, miss_rate, abs(row['load'] - .96), cid,
    )


def rank_full_precision(keys, observed):
    """Within a coverage band prefer verified judgements, then the weaker closing window."""
    bands = []
    for _, tier in groupby(sorted(keys), key=attrgetter('secondary_demand', 'challenge')):
        band = []
        for candidate in tier:
            if not band or candidate.negative_whole_stability > band_end:
                band = []
                bands.append(band)
                # Anchor to the leader to avoid chaining. Include an exact-width gap
                # even if floating-point subtraction rounded the boundary down.
                band_end = nextafter(candidate.negative_whole_stability + PRECISION_COVERAGE_BAND, inf)
            band.append(candidate)

    def within_band(candidate):
        return (candidate.chart_id not in observed, candidate.negative_closing_stability, candidate)

    return [candidate.chart_id for band in bands for candidate in sorted(band, key=within_band)]
