"""Real anonymous Cohort replay against frozen authorized Owner cases."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from real_owner_review import bootstrap,capture
from evaluate_r12 import write_private


def render(report):
    c=report['coverage']
    lines=['# BOT-R1.4 真实 Cohort 对照','',
        '复用原25条已填写评价，不要求重审。这是已知开发集回归，不是泛化或真实达成率验证。',
        '分位数是原生匿名观测；Rating 跨定数归属为 estimated，未重算其他玩家，也未重新计算核分位数。','',
        '| 接入阶段 | 谱面数 |','|---|---:|']
    for name in ('inputCharts','catalogMapped','revisionConfirmed','scoreIdentityConfirmed','ratingExact','ratingEstimated',
                 'validScoreDistributions','Sufficient','Limited','Insufficient'):
        lines.append(f'| {name} | {c[name]} |')
    lines+=['','| 模型 | 参与 Cohort 的不同谱面 | 各入口排名变化项次 | 新阶段目标数 |', '|---|---:|---:|---:|']
    for model,stats in c['models'].items():
        lines.append(f"| {model} | {stats['participatingCharts']} | {stats['rankChanged']} | {stats['targetsChanged']} |")
    lines+=['','## 原25条逐项对照','',
        'M3 从冻结 R1.3 技术决策继续接入群体证据；M1/M2 从相同 M0 候选开始。移出原动作不等于否定歌曲。',
        '无独立个人目标证据时，仅标记目标相对原群体的位置，原目标数值保留。','',
        '| 歌曲 / 谱面 | PB | 原目标 | M0 / M1 / M2 / M3 排名 | Cohort | 目标位置 |',
        '|---|---:|---:|---|---|---|']
    for case in report['cases']:
        q=case['cohort'];d=q.get('distribution')
        desc=f"{q['grade']} {d['q25']}/{d['q50']}/{d['q75']}" if d else 'unavailable'
        ranks=' / '.join(str(case['ranks'][m]) if case['ranks'][m] else '移出' for m in ('M0','M1','M2','M3'))
        lines.append(f"| [{case['title'].replace('|','/')} · {case['canonicalChartId']}]({case['chartUrl']}) | {case['pb']} | {case['originalTarget'].get('score')} | {ranks} | {desc} | {(q.get('targetPosition') or {}).get('band','unknown')} |")
    lines+=['','## 四张技术重点回归','', '| 谱面 | Revision | R1.3 保留 | M3 保留 | 技术证据 |','|---|---|---|---|---|']
    for case in report['cases']:
        if case['songId'] not in (1450,60,736,1100):continue
        mapping=case['mapping']
        signals=case['r13Training']
        lines.append(f"| {case['canonicalChartId']} | {mapping.get('revisionStatus','not_exported')} | {case['ranks']['R13'] is not None} | {case['ranks']['M3'] is not None} | "+
            '，'.join(key+':'+signals[key]['status'] for key in ('skillStimulus','technicalRelevance','difficultyFit','prerequisites'))+' |')
    lines+=['','## 限制','']+['- '+value for value in report['limitations']]
    lines+=['','完整逐谱映射、证据、模型输出与原案例键见 comparison.json；Bot 示例见 bot-preview.txt。','']
    return '\n'.join(lines)


def main():
    p=argparse.ArgumentParser()
    for name in ('center','artifact','mapping','r13-report','r12-bundle','original','feedback','legacy-rating','legacy-manifest','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--player-id',required=True)
    args=p.parse_args();root=Path(__file__).resolve().parents[2];center=args.center.resolve();out=args.output.resolve()
    if out.is_relative_to(root) or out.is_relative_to(center):raise ValueError('Private external output required')
    out.mkdir(parents=True,exist_ok=True,mode=0o700);out.chmod(0o700);bootstrap(center,out)
    authorized=(center/'userdata'/args.player_id,center/'userdata/.taiko-publications'/args.player_id)
    def guard(event,values):
        if event in ('sqlite3.connect','socket.connect','socket.getaddrinfo','subprocess.Popen'):raise PermissionError('No DB/network/process')
        if event=='open' and isinstance(values[0],(str,bytes)):
            path=Path(os.fsdecode(values[0])).resolve();mode,flags=values[1:3]
            if path.is_relative_to(center/'userdata') and not any(path.is_relative_to(a) for a in authorized):raise PermissionError('Other player forbidden')
            if path.is_relative_to(center) and ((isinstance(mode,str) and any(c in mode for c in 'wax+')) or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)):
                raise PermissionError('Business writes forbidden')
    sys.addaudithook(guard)
    from taiko_store.publication import PublicationStore
    from taiko_bot.recommendation_pilot.cohort import load_artifact,catalog_revision
    from taiko_bot.recommendation_pilot.review_adapter_r12 import digest,parse_owner_review
    from taiko_bot.recommendation_pilot.rating_mapping_r14 import estimate_legacy_coordinate,rating_contract
    from taiko_bot.recommendation_pilot.cohort_query_r14 import evaluate_native,release_semantics
    from taiko_bot.recommendation_pilot.cohort_models_r14 import run_cohort_models,canonical
    from taiko_bot.recommendation_pilot.reverse_target_r14 import reverse_target
    from taiko_bot.recommendation_pilot.cohort_bot_r14 import SCHEMA,parse_cohort_request,prepare_cohort,render_cohort
    from taiko_bot.recommendation_pilot import chart_mapping_r14 as mapper
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc
    prior=json.loads(args.r13_report.read_text());original=json.loads(args.original.read_text());r12=json.loads(args.r12_bundle.read_text())
    if original['player']['playerId']!=args.player_id:raise ValueError('Wrong authorized player')
    raw=args.feedback.read_text()
    if sha256(raw.encode()).hexdigest()!=prior['source']['feedbackSha256']:raise ValueError('Owner feedback changed')
    reviews=parse_owner_review(raw,original,known_at=datetime.fromtimestamp(args.feedback.stat().st_mtime,timezone.utc).isoformat(),
        original_markdown=args.original.with_suffix('.md').read_text())
    if len(reviews)!=25:raise ValueError('Exact25 review cases required')
    current,meta=capture(PublicationStore(center/'userdata',args.player_id))
    if meta['scoreSha256']!=original['player']['scoreSha256'] or digest(current)!=r12['currentFingerprint']:
        raise ValueError('Frozen authorized input changed')
    paths={n:center/'songs'/n for n in ('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')}
    if (center/'songs/song_data_raw.json').exists():paths['song_data_raw.json']=center/'songs/song_data_raw.json'
    revision=catalog_revision(paths)
    if revision!=r12['catalogRevision']:raise ValueError('Frozen catalog changed')
    snapshot=load_artifact(args.artifact);mapping=json.loads(args.mapping.read_text())
    if mapping.get('provenance',{}).get('mapperSha256')!=sha256(Path(mapper.__file__).read_bytes()).hexdigest():
        raise ValueError('Mapping implementation changed; rebuild manifest mapping')
    for path,expected in mapping['provenance']['inputHashes'].items():
        if sha256(Path(path).read_bytes()).hexdigest()!=expected:raise ValueError('Mapping input changed')
    if len(mapping['charts'])!=len(snapshot.charts):raise ValueError('Incomplete local mapping')
    default_ids,_=calc.identity_inputs()
    rating=estimate_legacy_coordinate(current['songs'],json.loads(paths['rating_structured_with_ids.json'].read_text()),
        args.legacy_rating.read_bytes(),snapshot,legacy_manifest=json.loads(args.legacy_manifest.read_text()),
        source_reference='user-designated local songs directory; manifest-verified legacy candidate',
        duplicate_groups=calc.PAIR_ID_GROUPS,default_ids=default_ids)
    now=datetime.now(timezone.utc);contract=release_semantics(snapshot)
    scores={}
    for record in current['songs']:
        try:key=f"{int(record['song_no'])}:{int(record['level'])}";value=int(record['high_score'])
        except (KeyError,ValueError,TypeError):continue
        scores[key]=max(scores.get(key,0),value)
    queries={key:evaluate_native(snapshot,entry,rating,pb=scores.get(key),as_of=now,semantics=contract)
             for key,entry in mapping['charts'].items()}
    cases_by_chart={c['canonicalChartId']:c for c in prior['cases']}
    modes={};runs={};previews=[]
    for mode,oldrun in prior['runs'].items():
        rows=oldrun['models']['M0'];refs={};technical={};personal={}
        for row in rows:
            chart=canonical(row);key=f"{row['song_id']}:{row['level']}"
            if key in mapping['charts']:
                refs[chart]=evaluate_native(snapshot,mapping['charts'][key],rating,pb=row.get('score'),
                    target_score=row.get('target_score'),as_of=now,semantics=contract)
            case=cases_by_chart.get(chart)
            if case:technical[chart]=case['r13Training']
            context=r12['contexts'].get(mode,{}).get(digest(row))
            if context:personal[chart]=context
        modes[mode]=dict(baselineHash=digest(rows),r13Rows=oldrun['models']['R1.3'],evidenceByChart=refs,
            personalContexts=personal,technicalByChart=technical)
        runs[mode]=run_cohort_models(rows,evidence_by_chart=refs,r13_rows=oldrun['models']['R1.3'],
            personal_contexts=personal,technical_by_chart=technical,as_of=now)
        if runs[mode]['models']['M0']!=rows or runs[mode]['models']['R13']!=oldrun['models']['R1.3']:raise ValueError('Frozen comparison drift')
    bundle=dict(schema=SCHEMA,currentFingerprint=digest(current),catalogRevision=revision,generatedAt=now.isoformat(),modes=modes)
    write_private(out/'cohort-bundle.json',bundle)
    labels={'stamina':'体力','speed':'高速处理','rhythm':'节奏处理','complex':'复合处理','accuracy_power':'精度力','daigouryoku':'大歌力'}
    for mode,run in runs.items():
        tail=('综合' if mode=='six:rating' else '专项 '+labels[mode[4:]] if mode.startswith('six:') else
            {'goku':'冲分 极','jinya':'冲分 金雅','full_combo':'皇冠 FC','dondaful':'皇冠 DF'}[mode])
        request=parse_cohort_request('试点 R1.4 M3 '+tail)
        actual,status,refs=prepare_cohort(run['models']['M0'],current=current,catalog_revision=revision,request=request,
            bundle_path=out/'cohort-bundle.json',as_of=now)
        if actual!=run or status!='R14_BOUND':raise ValueError('Bot bridge comparison drift')
        previews.append(render_cohort(actual,request,status=status,references=refs))
    cases=[]
    for oldcase in prior['cases']:
        case=deepcopy(oldcase);mode=case['mode'];chart=case['canonicalChartId'];key=f"{case['songId']}:{case['difficulty']}"
        case['mapping']=mapping['charts'].get(key,dict(reasonCodes=['chart_not_exported']))
        case['cohort']=modes[mode]['evidenceByChart'].get(chart,dict(status='unavailable',grade='Insufficient',reasonCodes=['chart_not_exported']))
        case['ranks']={model:next((i for i,row in enumerate(rows,1) if canonical(row)==chart),None)
            for model,rows in runs[mode]['models'].items()}
        target=case['originalTarget'].get('score')
        case['reverseTarget']=reverse_target(target,[case['cohort']],canonical_chart_id=chart)
        if case['ranks']['R13'] is None and case['ranks']['M3'] is not None:raise ValueError('R1.3 veto regressed')
        cases.append(case)
    coverage=dict(inputCharts=len(snapshot.charts),catalogMapped=sum(r['catalogIdentityStatus']=='verified' for r in mapping['charts'].values()),
        revisionConfirmed=sum(r['revisionStatus']=='verified' for r in mapping['charts'].values()),
        scoreIdentityConfirmed=sum(r['scoreStatus']=='verified' for r in mapping['charts'].values()),
        ratingExact=sum(q['status']=='available' and rating.get('status')=='exact' for q in queries.values()),
        ratingEstimated=sum(q['status']=='available' and rating.get('status')=='estimated_coordinate' for q in queries.values()),
        validScoreDistributions=sum(q['status']=='available' for q in queries.values()),
        **{grade:sum(q['grade']==grade for q in queries.values()) for grade in ('Sufficient','Limited','Insufficient')},
        rankingEligible=sum(q['allowedUses']['ranking'] for q in queries.values()),
        targetContextEligible=sum(q['allowedUses']['targetCalibration'] for q in queries.values()),
        models={name:dict(participatingCharts=len({c for run in runs.values() for c in run['audit'][name]['participatingCharts']}),
            targetAssessmentCharts=len({c for run in runs.values() for c in run['audit'][name]['targetAssessmentCharts']}),
            rankChanged=sum(run['audit'][name]['rankChanged'] for run in runs.values()),
            targetsChanged=sum(run['audit'][name]['targetsChanged'] for run in runs.values()),
            priorityCount=sum(len(run['audit'][name]['priority']) for run in runs.values())) for name in ('M1','M2','M3')},
        exactOwnerCases=len(cases),reverseEstimatedCases=sum(c['reverseTarget']['status']=='estimated' for c in cases),
        scope='Known-owner development set; observed aggregates and estimated coordinate attribution are separate')
    limitations=['Rating定数转换在同一授权成绩上重算，旧定数有本地manifest校验且复现导出中心；其属于Agent冻结输入的归属仍为estimated。',
        '群体分位数、n与ESS是实际导出观察；没有重算其他玩家或在当前Rating中心重加权。',
        '未知Revision只隔离对应谱面；不存在的导出谱面不补零。源时区、CI和匹配总体覆盖率缺失，全部保留未知。',
        'Limited只是有限参考，不证明个人能力、目标可达、FC/DF或Ready-Now；原B4硬门槛不变。',
        '只有一个Rating中心，不能插值出Rating曲线或实际达标者Rating分布；反向估计保持unavailable。',
        '没有个人B4分数证据时不新增目标数值；M2仍可给出原目标相对群体的独立位置。',
        '25例是参与过开发的已知评价，排序变化和规则回归不是泛化、接受率或成功率改善。']
    report=dict(schema='bot-r1.4-real-cohort-replay/1',generatedAt=now.isoformat(),coverage=coverage,ratingMapping=rating,
        ratingContract=rating_contract(),mapping=mapping,chartQueries=queries,cases=cases,runs=runs,limitations=limitations,
        source=dict(parentSha='ac96cbaec8b01b86df8b0d60bcff154eb30da9fb',feedbackSha256=sha256(raw.encode()).hexdigest(),
            originalSha256=sha256(args.original.read_bytes()).hexdigest(),r13ReportSha256=sha256(args.r13_report.read_bytes()).hexdigest(),
            generatorSha256=sha256(Path(__file__).read_bytes()).hexdigest(),player=meta))
    if catalog_revision(paths)!=revision:raise ValueError('Catalog changed during replay')
    write_private(out/'comparison.json',report);write_private(out/'owner-review-comparison.md',render(report))
    write_private(out/'coverage.json',coverage);write_private(out/'bot-preview.txt','\n\n'.join(previews))
    print(json.dumps(coverage,ensure_ascii=False))


if __name__=='__main__':main()
