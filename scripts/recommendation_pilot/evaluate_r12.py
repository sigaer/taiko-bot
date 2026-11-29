"""Explicit authorized private R1.2 review replay. No writes to business data/DB.

Replay is a development-set policy audit, not a heldout model effectiveness test.
Only anonymous aggregate counts may be copied into repository documentation.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from real_owner_review import bootstrap, capture

REASON_TEXT={
    'OWNER_TECHNICAL_PREREQUISITE_MISSING':'人工指出技术前提缺失',
    'OWNER_INSUFFICIENT_STIMULUS':'人工指出训练刺激不足',
    'TRAINING_OR_TECHNICAL_LIMITATION':'存在技术难点或训练维度不匹配',
    'TRAINING_READY_EVIDENCE_INCOMPLETE':'缺少训练专项 Ready-Now 证据',
    'OWNER_ACTION_TOO_HIGH':'人工认为目标或动作难度偏高',
    'OWNER_ACTION_TOO_LOW':'人工认为目标或动作难度偏低',
    'OWNER_INTEREST_LOW':'兴趣较低或暂缓练习',
    'RECENT_REPETITION_AND_LOW_INTEREST':'近期反复游玩且兴趣较低',
    'TARGET_ALREADY_ACHIEVED':'原目标已完成',
}


def write_private(path, value):
    text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:
        f.write(text)


def chart_structure(case, mapping, tja_root):
    from taiko_bot.recommendation_pilot.training_value import observations_from_section, select_unbranched_section
    relative=mapping.get(case['songId'])
    if not relative: return dict(status='unavailable',reason='explicit_tja_mapping_missing')
    path=(tja_root/relative).resolve()
    if not path.is_relative_to(tja_root) or not path.is_file():
        return dict(status='unavailable',reason='mapped_file_missing')
    raw=path.read_bytes()
    if len(raw)>2*1024*1024: return dict(status='unavailable',reason='source_too_large')
    try: text=raw.decode('utf-8-sig')
    except UnicodeDecodeError: text=raw.decode('cp932')
    course={4:'Oni',5:'Edit'}[case['difficulty']]
    try: section=select_unbranched_section(text,course)
    except ValueError as exc: return dict(status='unavailable',reason=str(exc))
    combo=sum(sum(d in '1234' for d in bar.raw_digits) for bar in section.bars)
    if combo!=case['chartInfo']['maxCombo'] or str(section.level)!=str(case['star']):
        return dict(status='unavailable',reason='catalog_course_level_or_note_count_mismatch',parsedNoteCount=combo)
    source=sha256(raw).hexdigest()
    binding=dict(canonicalChartId=case['canonicalChartId'],chartRevision=f'bot-local-tja-sha256:{source}:{course}',
        sourceHash=source,course=course,singleUnbranchedCourseVerified=True,
        evidenceRef='existing-tja-mapping:'+source)
    return dict(status='available',binding=binding,observations=observations_from_section(section,binding),
                mappingPath=relative,noteCount=combo,
                revisionSemantics='Local exact TJA bytes/course; not Agent chartRevision equivalence')


def render(report):
    names={'M0':'M0','R1.2-A':'R1.2-A','R1.2-B':'R1.2-B','R1.2-C':'R1.2-C'}
    lines=['# BOT-R1.2 私有 Owner Review 对照', '',
        '25条反馈通过 caseId、exactReviewKey、canonicalChartId 和冻结案例内容哈希逐一核对。原始反馈不改写，空字段保持未知。', '',
        '**这是已读反馈后的决策执行对照，不是留出测试。** B/C 使用已知反馈，不能用同25例声称泛化改善或达成率提高。', '',
        'M0 保留原输出；A 为群体证据修正，真实 Cohort unavailable；B 为训练价值/技术适配；C 再结合目标意见和兴趣。没有新增数值目标，也没有自动训练画像。', '',
        '| 歌曲 / 难度 | 类型 | 原目标 / PB | M0原排名 | A | B | C | 已知反馈后的处理依据 |',
        '|---|---|---|---:|---|---|---|---|']
    for c in report['cases']:
        rank=lambda m: '移出该动作' if c['modelRanks'][m] is None else '#'+str(c['modelRanks'][m])
        target=c['originalTarget']['score'] or c['originalTarget']['text'] or '无数值目标'
        reasons=c['diagnostics']['R1.2-C']['decision']['reasonCodes']
        label='；'.join(REASON_TEXT.get(r,r) for r in reasons) or '保留原候选；证据不足不进入A'
        lines.append(f"| [{c['title'].replace('|','/')} · {c['difficultyName']}]({c['chartUrl']}) | {c['mode']} | {target} / {c['pb'] if c['pb'] is not None else '无记录'} | {c['originalRank']} | {rank('R1.2-A')} · unavailable | {rank('R1.2-B')} | {rank('R1.2-C')} | {label} |")
    lines+=['', '## 精确案例与结构证据', '']
    for c in report['cases']:
        f=c['feedback'];signals=c['diagnostics']['R1.2-C']['signals']
        lines += [f"### {c['title']} · {c['canonicalChartId']}", '',
            f"caseId：`{c['caseId']}`；exactReviewKey：`{c['exactReviewKey']}`。", '',
            '原始填写：'+json.dumps(f['raw'],ensure_ascii=False),
            '字段归类：'+json.dumps({k:f[k]['value'] for k in ('plausibility','target_assessment','interest','technical_mismatch','training_value')},ensure_ascii=False),
            '独立信号：'+json.dumps({k:v['status'] for k,v in signals.items()},ensure_ascii=False),
            'TJA结构：'+json.dumps(c['structureEvidence'],ensure_ascii=False),
            '维度上限核验：'+json.dumps(c.get('dimensionProgress'),ensure_ascii=False), '']
    lines+=['## 限制与使用', '']+['- '+s for s in report['limitations']]
    lines+=['', '私有结构化反馈：structured-feedback.json；完整对照：comparison.json；Bot候选反馈制品：bot-feedback-bundle.json。',
        '候选环境显式配置 TAIKO_R12_REVIEW_BUNDLE 后，可使用 `推荐歌曲 试点 R1.2 C 专项 体力` 等原模式；本轮未配置或部署生产。', '']
    return '\n'.join(lines)


def main():
    p=argparse.ArgumentParser()
    for name in ('feedback','original','authority','cohort','center','tja-root','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--player-id',required=True)
    args=p.parse_args();center=args.center.resolve();output=args.output.resolve();tja_root=args.tja_root.resolve()
    source=Path(__file__).resolve().parents[2]
    if output.is_relative_to(center) or output.is_relative_to(source): raise ValueError('Private output must be outside production/source')
    output.mkdir(mode=0o700,parents=True,exist_ok=True);output.chmod(0o700)
    bootstrap(center,output)
    allowed_player=(center/'userdata'/args.player_id,center/'userdata/.taiko-publications'/args.player_id)
    def guard(event,values):
        if event in ('sqlite3.connect','socket.connect','socket.getaddrinfo','subprocess.Popen'):
            raise PermissionError('No DB, network or process access in private replay')
        if event=='open' and isinstance(values[0],(str,bytes)):
            path=Path(os.fsdecode(values[0])).resolve();mode,flags=values[1:3]
            if path.is_relative_to(center) or path.is_relative_to(tja_root):
                if (isinstance(mode,str) and any(x in mode for x in 'wax+')) or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
                    raise PermissionError('Read-only production/chart sources')
            if path.is_relative_to(center/'userdata') and not any(path.is_relative_to(a) for a in allowed_player):
                raise PermissionError('Other player input not authorized')
        if event in ('os.mkdir','os.remove','os.rename','os.rmdir') and isinstance(values[0],(str,bytes)):
            if Path(os.fsdecode(values[0])).resolve().is_relative_to(center): raise PermissionError('No production mutation')
    sys.addaudithook(guard)
    from taiko_store.publication import PublicationStore
    from taiko_bot.recommendation_pilot.review_adapter_r12 import parse_owner_review, aggregate_reviews,digest
    from taiko_bot.recommendation_pilot.decision_r12 import run_refinement,assess_row,MODELS
    from taiko_bot.recommendation_pilot.cohort import load_artifact,catalog_revision
    from taiko_bot.recommendation_pilot.cohort_evidence_r12 import evaluate_cohort
    from taiko_bot.recommendation_pilot.refinement_bot import prepare_refinement,parse_refinement_request,render_refinement
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc
    from sakura_taiko_core.parser.tja_mapping import normalize_song_tja_mapping
    from sakura_taiko_core.recommendation.target_score import required_dims_for_target_accuracy
    from taiko_bot.recommendation_pilot.six_dimension import chart_feature
    original=json.loads(args.original.read_text());authority=json.loads(args.authority.read_text())
    if original['player']['playerId']!=args.player_id: raise ValueError('Authorized player mismatch')
    current,capture_meta=capture(PublicationStore(center/'userdata',args.player_id))
    if capture_meta['scoreSha256']!=original['player']['scoreSha256']:
        raise ValueError('Current score snapshot changed: do not reuse exact feedback on new input')
    now=datetime.now(timezone.utc);known=datetime.fromtimestamp(args.feedback.stat().st_mtime,timezone.utc).isoformat()
    raw=args.feedback.read_text();reviews=parse_owner_review(raw,original,known_at=known,
        original_markdown=args.original.with_suffix('.md').read_text())
    if len(reviews)!=25: raise ValueError('Expected all 25 original cases')
    feedback_by_id={r['scope']['caseId']:r for r in reviews}
    paths={n:center/'songs'/n for n in ('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')}
    if (center/'songs/song_data_raw.json').exists(): paths['song_data_raw.json']=center/'songs/song_data_raw.json'
    revision=catalog_revision(paths)
    if revision!=original['catalog']['botInputRevision'] or authority['catalogRevision']!=original['catalog']['catalogRevision']:
        raise ValueError('Catalog changed: frozen review must not be silently rebound')
    artifact=load_artifact(args.cohort)
    native_diagnostics=artifact.diagnostics()
    mapping=normalize_song_tja_mapping(json.loads((center/'songs/song_id2tjapath.json').read_text()))
    rating_path=paths['rating_structured_with_ids.json']
    rating_rows=calc.compute_all_from_userdata_records(current['songs'],rating_path,collapse_duplicate_versions=False)
    _,song_features,table=calc.build_all_stats_from_records(current['songs'],rating_path)
    features={(s['id'],s['level']):chart_feature(s) for s in song_features.values()}
    cases=[];contexts={}
    attrs={'stamina':'stamina','speed':'speed','rhythm':'rhythm','complex':'complex_proc','accuracy_power':'accuracy_power','daigouryoku':'big_song'}
    for c0 in original['cases']:
        c=deepcopy(c0);row=c['models']['M0'];feedback=feedback_by_id[c['caseId']]
        training_dim=c['mode'][4:] if c['mode'].startswith('six:') and c['mode']!='six:rating' else None
        ctx=dict(scope=feedback['scope'],feedback=feedback,currentPB=c['pb'],targetScore=row.get('target_score'),
            candidateSha256=digest(row),identity=dict(songId=c['songId'],level=c['difficulty'],canonicalChartId=c['canonicalChartId']),
            trainingDimension=training_dim,crown=c['crown'],familyId=f"catalog-song:{c['songId']}")
        structure=dict(status='not_requested',reason='bounded_four_feedback_problem_charts_only')
        if feedback['technical_mismatch']['value'] or feedback['training_value']['value']=='insufficient':
            structure=chart_structure(c,mapping,tja_root)
            if structure['status']=='available': ctx.update(structure=structure['observations'],chartBinding=structure['binding'])
        if training_dim in attrs:
            values=sorted((getattr(r,attrs[training_dim]) for r in rating_rows),reverse=True)
            feature=features.get((c['songId'],c['difficulty']))
            ceiling=required_dims_for_target_accuracy(feature=feature,target_accuracy=1.0,const_table=table) if feature else None
            dimension='big_song' if training_dim=='daigouryoku' else training_dim
            if ceiling and len(values)>=20:
                ctx['dimensionProgress']=dict(scope=deepcopy(ctx['scope']),dimension=training_dim,
                    maximumAttainableValue=ceiling[dimension],currentTop20Cutoff=values[19],
                    evidenceRef='core-v1:required_dims_for_target_accuracy:accuracy=1;achieved-top20-cutoff',
                    semantics='Analytic chart dimension ceiling, not predicted score or a claim of zero physical training benefit')
        contexts.setdefault(c['mode'],{})[digest(row)]=ctx
        c.update(feedback=feedback,structureEvidence=structure,dimensionProgress=ctx.get('dimensionProgress'))
        cases.append(c)
    bundle=dict(schema='bot-r1.2-feedback-bundle/1',currentFingerprint=digest(current),catalogRevision=revision,
                knownAt=known,contexts=contexts)
    write_private(output/'bot-feedback-bundle.json',bundle)
    model_outputs={mode:run_refinement(outputs['M0'],contexts=contexts.get(mode,{}),as_of=now)
                   for mode,outputs in original['fullModelOutputs'].items()}
    for mode,outputs in model_outputs.items():
        assert outputs['M0']==original['fullModelOutputs'][mode]['M0']
        assert outputs['R1.2-A']==outputs['M0']
    for c in cases:
        ctx=contexts[c['mode']][digest(c['models']['M0'])]
        c['diagnostics']={m:assess_row(c['models']['M0'],context=ctx,as_of=now,model=m,
            original_rank=c['originalRank'])['refinement'] for m in MODELS[1:]}
        c['cohortAudit']=evaluate_cohort(c['models']['M0'],artifact=artifact,as_of=now)
        c['modelRanks']={m:next((i for i,r in enumerate(model_outputs[c['mode']][m],1)
            if (r['song_id'],r['level'])==(c['songId'],c['difficulty'])),None) for m in MODELS}
    portable=dict(schema='bot-r1.2-development-replay/1',feedback=aggregate_reviews(reviews),
        frozenOwnerCaseCount=25,cohortEligibleCharts=native_diagnostics['calibrationEligibleCharts'],
        cohortExportCharts=native_diagnostics['chartCount'],
        models={m:dict(retainedReviewCases=sum(c['modelRanks'][m] is not None for c in cases),
            removedReviewCases=sum(c['modelRanks'][m] is None for c in cases),
            changedRankReviewCases=sum(c['modelRanks'][m] is not None and c['modelRanks'][m]!=c['originalRank'] for c in cases),
            readyNowCases=sum(c['diagnostics'].get(m,{}).get('decision',{}).get('readiness')=='ready_now' for c in cases)) for m in MODELS},
        evidenceLimits=dict(heldoutCases=0,humanSuccessRate=None,generalizationImprovement=None,
                           methodology='Owner-informed policy execution; not predictive validation'))
    def outcome(model, predicate):
        selected=[c for c in cases if predicate(c['feedback'])]
        # These count execution of known feedback, never independent detection.
        return dict(reviewCases=len(selected),
            excluded=sum(c['modelRanks'][model] is None for c in selected),
            retainedLowerPriority=sum(c['modelRanks'][model] is not None and model in ('R1.2-B','R1.2-C')
                and c['diagnostics'][model]['decision']['priority']=='deprioritized' for c in selected))
    predicates={
        'ownerTooHigh':lambda f:f['target_assessment']['value']=='too_high',
        'ownerSlightlyHigh':lambda f:f['target_assessment']['value']=='slightly_high',
        'ownerTooLow':lambda f:f['target_assessment']['value'] in ('too_low','slightly_low'),
        'technicalConcern':lambda f:f['technical_mismatch']['value'] is not None,
        'insufficientTraining':lambda f:f['training_value']['value']=='insufficient',
        'lowInterest':lambda f:f['interest']['value'] in ('defer','not_interested','mixed'),
    }
    for model,metrics in portable['models'].items():
        metrics['knownFeedbackHandling']={key:outcome(model,predicate) for key,predicate in predicates.items()}
        metrics['readyNowQualificationRate']=None  # Empty A denominator, not a 0% success rate.
        metrics['numericTargetsChanged']=0
    portable['boundedStructureEvidence']=dict(requestedCharts=4,
        verifiedCharts=sum(c['structureEvidence']['status']=='available' for c in cases),
        technicalClassifierValidated=False)
    report=dict(schema='bot-r1.2-private-comparison/1',generatedAt=now.isoformat(),
        source=dict(baseSha='4260fd8ea65b472cbe9dce8f887ceb2dee588f9b',feedbackSha256=sha256(raw.encode()).hexdigest(),
            originalSha256=sha256(args.original.read_bytes()).hexdigest(),player=capture_meta,
            generatorSha256=sha256(Path(__file__).read_bytes()).hexdigest()),
        aggregate=portable,cohort=native_diagnostics,cases=cases,modelOutputs=model_outputs,
        limitations=['25例全部参与规则开发和反馈重放，没有留出集，不能报告泛化改善或个人成功概率。',
            '真实743谱面Cohort未通过身份及统计契约，A和反向目标达成者Rating分布unavailable；不展示其分位数、不改变目标。',
            '技术/训练/兴趣意见仅绑定该玩家的冻结快照与具体动作，未写入全局曲库标签；新的成绩快照使此制品失效。',
            'TJA仅读取四个明确问题谱面的现有映射，输出小节内网格/音符计数；不推断双跳手法，不覆盖跨小节、分支、视觉或实际速度。',
            'Top20维度上限只反映Rating增长空间，不证明身体训练收益为零。',
            '正面Owner意见和六维匹配不能单独获得Ready-Now；本轮真实A组仍为空。',
            '新Bot五类反馈先采集，未自动重建精确关联制品；不直接更新六维画像。',
            '未来需独立技术前提与刺激充分性证据、真实试打留出结果及已验证Cohort契约。'])
    if catalog_revision(paths)!=revision: raise ValueError('Catalog changed during replay')
    # Exercise the actual text bridge using exact current input; no FeedbackStore/DB.
    examples=[]
    from real_owner_review import MODE_NAMES
    for mode in contexts:
        if mode.startswith('six:'):
            basis=mode[4:]
            label={'stamina':'体力','speed':'高速处理','rhythm':'节奏处理','complex':'复合处理','accuracy_power':'精度力','daigouryoku':'大歌力'}.get(basis)
            tail='综合' if basis=='rating' else '专项 '+label
        else: tail={'goku':'冲分 极','jinya':'冲分 金雅','full_combo':'皇冠 FC','dondaful':'皇冠 DF'}[mode]
        request=parse_refinement_request('试点 R1.2 C '+tail)
        actual,status=prepare_refinement(original['fullModelOutputs'][mode]['M0'],current=current,
            catalog_revision=revision,request=request,bundle_path=output/'bot-feedback-bundle.json',as_of=now)
        assert actual==model_outputs[mode] and status=='EXACT_FEEDBACK_BOUND'
        examples.append(render_refinement(actual[request.model],request,binding_status=status))
    write_private(output/'structured-feedback.json',dict(schema='bot-r1.2-structured-private-feedback/1',sourceSha256=sha256(raw.encode()).hexdigest(),reviews=reviews))
    write_private(output/'comparison.json',report);write_private(output/'owner-review-comparison.md',render(report))
    write_private(output/'bot-preview.txt','\n\n'.join(examples)+'\n')
    write_private(output/'aggregate.json',portable)
    print(json.dumps(dict(caseCount=len(cases),models=portable['models'],cohortEligibleCharts=0,
        structureAvailable=sum(c['structureEvidence']['status']=='available' for c in cases)),ensure_ascii=False))


if __name__=='__main__': main()
