"""Explicit PB pilot delivery from an input-bound private experiment artifact."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path

from .actionability import evaluate,compose_priority
from .pb_recommendation_r173 import run_pb_models,render_pb
from .review_adapter_r12 import digest


def parse(tail):
    parts=tail.split()
    if (len(parts) not in (4,5) or parts[:2]!=['试点','R1.7.3']
            or parts[2] not in ('M0','M1','M2','M3') or parts[3].upper()!='PB'
            or len(parts)==5 and parts[4] not in ('1','2','3','4')):
        raise ValueError('用法：推荐歌曲 试点 R1.7.3 M0|M1|M2|M3 PB [1-4页]')
    return parts[2],int(parts[4]) if len(parts)==5 else 1


def bound_rows(report,*,current,as_of):
    fingerprint=digest(current)
    if (report.get('schema')!='bot-r1.7.3-pb-comparison/1'
            or report.get('source',{}).get('currentFingerprint')!=fingerprint):
        raise ValueError('PB材料与当前成绩不一致，请重新生成；未使用旧快照作为当前结果。')
    rows=deepcopy(report['fullCandidates'])
    for row in rows:
        prediction=row.get('prediction') or {};evidence=prediction.get('evidence')
        if evidence and (evidence.get('scope',{}).get('profile')!=fingerprint
                or evidence.get('scope',{}).get('scoreRevision')!=report['source']['player']['scoreSha256']):
            raise ValueError('PB个人预测输入不一致。')
        for key in ('dailyAction','challengeAction'):
            if row.get(key):
                row[key]['actionability']=evaluate(row[key]['action'],evidence,as_of=as_of)
    return rows


def handle(tail,*,current,root,bundle_path,verify,as_of=None):
    model,page=parse(tail)
    if not bundle_path:return 'PB提升推荐尚无当前私有材料；原推荐命令仍可使用。'
    verify()
    path=Path(bundle_path)
    if path.stat().st_size>64*1024*1024:raise ValueError('PB材料大小超过本入口限制。')
    report=json.loads(path.read_text())
    sources=report.get('source',{}).get('publicSourceInputs',{})
    if not all(k in sources for k in ('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')):
        raise ValueError('PB材料缺少曲库输入绑定。')
    def check():
        for name,entry in sources.items():
            if Path(name).name!=name:raise ValueError('Invalid public input name')
            if sha256((Path(root)/'songs'/name).read_bytes()).hexdigest()!=entry['sha256']:
                raise ValueError('PB材料与当前曲库不一致，请重新生成。')
    check()
    result=run_pb_models(bound_rows(report,current=current,as_of=as_of or datetime.now(timezone.utc)))
    visible=result['models'][model][(page-1)*5:page*5]
    priority=compose_priority(visible,limit=5)
    a={r['canonicalChartId'] for r in priority}
    for row in visible:row['group']='A' if row['canonicalChartId'] in a else 'B'
    check();verify()
    return f'R1.7.3 {model} + PB · 第{page}页\n'+(render_pb(visible) if visible else '本页暂无足够证据的PB提升候选。')
