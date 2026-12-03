"""Explicit R1.4 Bot experiment bridge over a current-input-bound local bundle."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .bot import parse_request, render
from .review_adapter_r12 import digest
from .cohort_models_r14 import run_cohort_models, canonical
from .actionability import compose_priority

SCHEMA='bot-r1.4-experiment-bundle/1'


def parse_cohort_request(tail):
    parts=tail.split()
    if len(parts)<4 or parts[:2]!=['试点','R1.4'] or parts[2] not in ('M0','M1','M2','M3','R1.3'):
        raise ValueError('用法：推荐歌曲 试点 R1.4 M0/M1/M2/M3/R1.3 综合/冲分/皇冠/专项/自由探索')
    return replace(parse_request(' '.join(['试点','M0',*parts[3:]])),model='R13' if parts[2]=='R1.3' else parts[2])


def prepare_cohort(rows,*,current,catalog_revision,request,bundle_path=None,as_of=None):
    now=as_of or datetime.now(timezone.utc)
    fallback=run_cohort_models(rows,as_of=now)
    if not bundle_path:return fallback,'R14_BUNDLE_UNAVAILABLE',{}
    try:
        with Path(bundle_path).open('rb') as f:raw=f.read(16*1024*1024+1)
        if len(raw)>16*1024*1024:return fallback,'R14_BUNDLE_TOO_LARGE',{}
        bundle=json.loads(raw)
        if not isinstance(bundle,dict) or bundle.get('schema')!=SCHEMA:return fallback,'R14_SCHEMA_MISMATCH',{}
        if bundle.get('currentFingerprint')!=digest(current) or bundle.get('catalogRevision')!=catalog_revision:
            return fallback,'R14_INPUT_CHANGED',{}
        generated=datetime.fromisoformat(bundle['generatedAt'])
        if not generated.tzinfo or not timedelta(0)<=now-generated<=timedelta(days=30):return fallback,'R14_BUNDLE_TIME_INVALID',{}
        mode=request.target_key or 'six:'+request.basis
        entry=bundle['modes'][mode]
        if not isinstance(entry,dict) or entry.get('baselineHash')!=digest(rows):return fallback,'R14_CANDIDATES_CHANGED',{}
        refs=entry.get('evidenceByChart',{});r13=entry.get('r13Rows');technical=entry.get('technicalByChart',{})
        if not isinstance(refs,dict) or not isinstance(r13,list) or not all(isinstance(r,dict) for r in r13):
            return fallback,'R14_CONTEXT_INVALID',{}
        contexts=entry.get('personalContexts',{})
        if not isinstance(contexts,dict) or not isinstance(technical,dict):return fallback,'R14_CONTEXT_INVALID',{}
        result=run_cohort_models(rows,evidence_by_chart=refs,r13_rows=r13,personal_contexts=contexts,
            technical_by_chart=technical,as_of=now)
        return result,'R14_BOUND',refs
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return fallback,'R14_BUNDLE_INVALID',{}


def render_cohort(result,request,*,status,references=None,token=None):
    rows=result['models'][request.model]
    text=render(rows,request,token=token)
    if request.model=='M0':return text
    text=text.replace('\n本次使用 M0：未启用或没有可靠的匹配群体证据。','')
    start=(request.page-1)*5;visible=rows[start:start+5]
    lines=[text,'R1.4 '+status+'；Cohort、个人目标和技术训练证据分别判断。']
    for index,row in enumerate(visible,start+1):
        ev=(references or {}).get(canonical(row),{})
        ev=ev if isinstance(ev,dict) else {}
        d=ev.get('distribution') if isinstance(ev,dict) else None
        if ev.get('status')!='available' or not isinstance(d,dict):
            lines.append(f'{index}. Cohort unavailable；保留对应基线。');continue
        if d.get('ratingMappingEstimated'):
            lines.append('Rating 坐标归属 estimated：旧定数复算中心一致，但生产端定数绑定未验证；分位数为原始观测。')
        lines.append(f"{index}. {ev['grade']} 原中心群体 PB：Q25 {d['q25']} / Q50 {d['q50']} / Q75 {d['q75']}；n {d['distinctPlayerCount']} / ESS {d['effectiveSampleSize']:.1f}。")
        lines.append('原导出 Rating 中心 '+str(d['ratingCenter'])+'；统计截止 '+str(d['asOf'])+'（源时区未知）。')
        if not ev.get('allowedUses',{}).get('ranking'):
            lines.append('仅原中心描述，不参与当前玩家的 Rating 匹配排序或目标校准。')
        else:lines.append('有限实验参考；原中心分布未在新 Rating 坐标上重加权。')
        lines.append('CI、匹配总体覆盖率未知；群体 PB 分位数不是个人成功率或下一次成绩。')
        assessment=row.get('cohortTargetAssessment',{})
        if assessment.get('status')=='reference_only':
            label={'above_q75':'高于 Q75','below_q25':'低于 Q25','within_iqr':'位于 Q25–Q75'}[assessment['position']]
            lines.append('原目标'+label+'；个人可达性仍需独立证据。')
        practice=row.get('cohortPracticeTarget')
        if practice:lines.append(f"个人证据支持的可选阶段目标 {practice['suggestedTargetScore']}（+{practice['practiceGap']}），原目标保留。")
    priority=compose_priority(visible,limit=5)
    ready=sum(r['actionability']['readiness']=='ready_now' for r in priority)
    lines.append(f'A 优先尝试：{len(priority)}首，Ready-Now {ready}首；至少50%硬门槛，证据不足允许空组。')
    return '\n'.join(lines)
