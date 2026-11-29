"""Thin opt-in Bot adapter for bounded R1.3 search, without interaction redesign."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .bot import parse_request, render, _safe_title
from .refinement_bot import prepare_refinement, render_refinement
from .review_adapter_r12 import digest
from .adaptive_discovery_r13 import run_adaptive

SCHEMA = 'bot-r1.3-discovery-bundle/1'
MAX_BYTES = 8 * 1024 * 1024


def parse_adaptive_request(tail):
    parts = tail.split()
    if parts[:2] != ['试点', 'R1.3']:
        raise ValueError('用法：推荐歌曲 试点 R1.3 [M0/R1.2/R1.3] 专项 体力（兼容原模式和分页）')
    suffix = parts[2:]
    model = suffix.pop(0) if suffix and suffix[0] in ('M0','R1.2','R1.3') else 'R1.3'
    return replace(parse_request(' '.join(['试点','M0',*suffix])),model=model)


def load_bundle(path, *, current, catalog_revision, as_of):
    if not path:
        return None, 'DISCOVERY_EVIDENCE_UNAVAILABLE'
    try:
        with Path(path).open('rb') as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw)>MAX_BYTES:
            return None,'DISCOVERY_BUNDLE_TOO_LARGE'
        bundle = json.loads(raw)
        if not isinstance(bundle,dict) or bundle.get('schema')!=SCHEMA:
            return None,'DISCOVERY_SCHEMA_MISMATCH'
        if bundle.get('currentFingerprint')!=digest(current) or bundle.get('catalogRevision')!=catalog_revision:
            return None,'DISCOVERY_INPUT_REVISION_MISMATCH'
        known=datetime.fromisoformat(bundle['knownAt'])
        if not known.tzinfo or not timedelta(0)<=as_of-known<=timedelta(days=30):
            return None,'DISCOVERY_TIME_INVALID'
        for key in ('r12Contexts','candidateContexts','playerEvidence'):
            if not isinstance(bundle.get(key),dict):
                return None,'DISCOVERY_CONTEXT_INVALID'
        return bundle,'DISCOVERY_BOUND'
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        return None,'DISCOVERY_BUNDLE_INVALID'


def prepare_adaptive(rows, *, current, catalog_revision, request, bundle_path=None,
                     r12_bundle_path=None, candidate_pool=(), as_of=None):
    now=as_of or datetime.now(timezone.utc)
    bundle,status=load_bundle(bundle_path,current=current,catalog_revision=catalog_revision,as_of=now)
    mode=request.target_key or 'six:'+request.basis
    if bundle is None:
        r12,_=prepare_refinement(rows,current=current,catalog_revision=catalog_revision,
            request=replace(request,model='R1.2-C'),bundle_path=r12_bundle_path,as_of=now)
        return dict(models={'M0':deepcopy(rows),'R1.2':r12['R1.2-C'],'R1.3':deepcopy(r12['R1.2-C'])},
                    discovery=dict(status=status,triggered=False,considered=0,replacements=0)),status
    contexts=bundle['r12Contexts'].get(mode,{})
    candidates=bundle['candidateContexts'].get(mode,{})
    evidence=bundle['playerEvidence'].get(mode,{})
    if not isinstance(contexts,dict):
        return prepare_adaptive(rows,current=current,catalog_revision=catalog_revision,request=request,
                                r12_bundle_path=r12_bundle_path,as_of=now)
    candidates=candidates if isinstance(candidates,dict) else {}
    evidence=evidence if isinstance(evidence,dict) else {}
    result=run_adaptive(rows,contexts=contexts,candidate_pool=candidate_pool,
        candidate_contexts=candidates,player_evidence=evidence,
        target_dimension=request.basis if request.mode=='专项' else None,as_of=now)
    return result,status


def render_adaptive(result, request, *, token=None):
    rows=result['models'][request.model]
    if request.model=='R1.2':
        return render_refinement(rows,replace(request,model='R1.2-C'),token=token)
    text=render(rows,request,token=token)
    if request.model=='M0':
        return text
    text=text.replace('\n本次使用 M0：未启用或没有可靠的匹配群体证据。','')
    text=text.replace('现有算法未返回符合条件的候选。','本轮没有证据充分的候选；可查看同模式 M0 对照。')
    trace=result['discovery'];start=(request.page-1)*5
    lines=[text,f"替代搜索：检查{trace.get('considered',0)}个候选，接纳{trace.get('replacements',0)}个；不足时不补位。"]
    available_cohort=0
    from .refinement_bot import _cohort_lines
    for index,row in enumerate(rows[start:start+5],start+1):
        adaptive=row.get('adaptive',{})
        if adaptive.get('role')=='replacement':
            signals=adaptive['training']
            labels={'skillStimulus':'训练刺激','technicalRelevance':'结构相关性','difficultyFit':'难度适配'}
            lines.append(f'{index}. 替代候选：'+ '；'.join(label+'：'+str(signals.get(key,{}).get('status','unknown')) for key,label in labels.items()))
            lines.append('依据为绑定的谱面结构、已验证个人技术参考与专用动作门槛；不代表训练效果保证。')
            cohort_lines=_cohort_lines(index,adaptive.get('cohort'))
            if cohort_lines: available_cohort+=1;lines.extend(cohort_lines)
        else:
            lines.append(f'{index}. 保留 R1.2 候选；没有据此补造技术训练解释。')
    from .actionability import compose_priority
    priority=compose_priority(rows[start:start+5],limit=5)
    ready=sum(row['actionability']['readiness']=='ready_now' for row in priority)
    lines.append(f'A 优先尝试：{len(priority)}首，Ready-Now {ready}首；至少50%硬门槛。')
    if priority:
        lines.append('A组：'+'、'.join(_safe_title(row['title']) for row in priority))
    if not available_cohort:
        lines.append('Cohort unavailable：群体校准回退 M0；独立结构匹配不等于个人成功概率。')
    return '\n'.join(lines)
