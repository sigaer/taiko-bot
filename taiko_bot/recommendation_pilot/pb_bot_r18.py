"""Explicit, input-bound R1.8 candidate delivery. Never enabled by default."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
from .actionability import compose_priority
from .actionability_r18 import evaluate
from .review_adapter_r12 import digest

MODELS={'V1':'V1 Only','V2':'V2 Only','V1V2':'V1 + V2','V1C':'V1 + Cohort',
        'V2C':'V2 + Cohort','V1V2C':'V1 + V2 + Cohort','Full':'Full Model'}


def parse(tail):
    p=tail.split()
    if (not 4<=len(p)<=6 or p[:2]!=['试点','R1.8'] or p[2] not in MODELS or p[3]!='PB'
        or len(p)>4 and p[4] not in ('stable','challenge') or len(p)>5 and p[5] not in ('1','2','3','4')):
        raise ValueError('用法：推荐歌曲 试点 R1.8 Full|V1|V2|V1V2|V1C|V2C|V1V2C PB [stable|challenge] [1-4]')
    return MODELS[p[2]],'pb_challenge' if len(p)>4 and p[4]=='challenge' else 'stable',int(p[5]) if len(p)>5 else 1


def bound_rows(report, *, current, variant, kind, as_of):
    fingerprint=digest(current)
    if report.get('scoringReference',{}).get('rollSpeedIPS')!=20:
        raise ValueError('R1.8材料必须按20次/秒重算')
    if report.get('schema')!='bot-r1.8-comparison/1' or report.get('source',{}).get('currentFingerprint')!=fingerprint:
        raise ValueError('R1.8材料与当前成绩不一致')
    comparisons={r['canonicalChartId']:r for r in report['crossValidation']['rows']}
    out=[]
    for source in report['fusion']['models'][variant][kind]:
        row=deepcopy(source);chart=row['canonicalChartId'];decision=report['fusion']['decisions'][chart][variant]
        target=decision['targets'][kind]
        if decision['confidence']=='Low' or kind=='pb_challenge' and decision['confidence']!='High':continue
        if target['executableTarget']!=row['selectedAction']['targetScore']:raise ValueError('target binding mismatch')
        p=comparisons[chart]['models'][target['sourceModel']]['modelSpecificEvidence'];e=p.get('evidence') or {}
        if p.get('referenceRollSpeedIPS')!=20:raise ValueError('R1.8预测连打参数不一致')
        reference=p.get('referenceScoreCeiling',p.get('scoreCeiling'))
        if type(reference) is not int or target['executableTarget']>reference:continue
        if e.get('scope',{}).get('profile')!=fingerprint or row['action']!=row['selectedAction']['action']:
            raise ValueError('R1.8预测或动作绑定不一致')
        row['actionability']=evaluate(row['action'],e,as_of=as_of)
        if row['actionability']['readiness'] not in ('ready_now','reasonable_stretch'):continue
        row['selectedAction']['actionability']=row['actionability'];out.append(row)
    return out


def handle(tail, *, current, root, bundle_path, verify, as_of=None):
    variant,kind,page=parse(tail)
    if not bundle_path:return 'R1.8候选尚无当前私有材料。'
    verify();path=Path(bundle_path)
    if path.stat().st_size>256*1024*1024:raise ValueError('R1.8材料超出大小限制')
    report=json.loads(path.read_text());sources=report.get('source',{}).get('publicSourceInputs',{})
    if not {'song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json'}<=sources.keys():raise ValueError('缺少曲库绑定')
    def check():
        for name,record in sources.items():
            if Path(name).name!=name:raise ValueError('Invalid public input name')
            if sha256((Path(root)/'songs'/name).read_bytes()).hexdigest()!=record['sha256']:raise ValueError('当前曲库已改变')
    check()
    visible=bound_rows(report,current=current,variant=variant,kind=kind,as_of=as_of or datetime.now(timezone.utc))[(page-1)*5:page*5]
    priority={r['canonicalChartId'] for r in compose_priority(visible,limit=5)}
    lines=[f'R1.8 {variant} · {"稳定目标" if kind=="stable" else "PB挑战"} · 第{page}页（实验，非成功保证）']
    for row in visible:
        a=row['selectedAction'];group='A' if row['canonicalChartId'] in priority else 'B'
        lines.append(f"{row['rank']}. {row['title']} · course {row['level']}\nPB {row['currentPB']:,} → {a['targetScore']:,}\n证据 {row['confidence']} · {group} / {row['actionability']['readiness']}\n{row['viewerUrl']}")
    if not visible:lines.append('本页没有证据充分且通过动作检查的目标。')
    check();verify();return '\n\n'.join(lines)
