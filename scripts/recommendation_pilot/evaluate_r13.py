"""Authorized, bounded R1.3 private replay. No DB, remote Agent, or library scan."""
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
from real_owner_review import bootstrap, capture
from evaluate_r12 import write_private

FOCUS = ((1450,5),(60,4),(736,5),(1100,5))  # Report scope, never algorithm labels.
REGRESSION_SONGS = (765,1450,736,60,1507,463,1100)
NEW_CHART_BUDGET = 24


def render(report):
    lines=['# BOT-R1.3 私有真实案例与替代搜索对照','',
        '复用原25条精确反馈，不新增人工评价要求。这是开发集回归，不是泛化效果测试。',
        'M0与R1.2保持冻结；R1.3在技术/目标问题出现后扩展现有召回。群体校准仍unavailable。',
        f"本次检查{report['aggregate']['consideredCandidates']}个候选，读取{report['aggregate']['readTjaFiles']}个TJA文件，接纳{report['aggregate']['models']['R1.3']['replacements']}个替代动作。缺少独立个人技术/B4证据时保留空缺，不把搜索池冒充推荐。",
        '六维负荷、记谱结构、训练刺激和个人技术前提分开；有PB或全良不等于已验证技术前提。','',
        '| 歌曲 / 谱面 | 原入口 | M0排名 | R1.2排名 | R1.3排名 | 归一化负荷 | 该入口替代搜索 |',
        '|---|---|---:|---:|---:|---|---|']
    for case in report['cases']:
        ranks=case['r13Ranks'];match=case['r13SixDimension'];trace=report['runs'][case['mode']]['discovery']
        value=lambda x:'移出具体动作' if x is None else str(x)
        lines.append(f"| [{case['title'].replace('|','/')} · {case['canonicalChartId']}]({case['chartUrl']}) | {case['mode']} | {value(ranks['M0'])} | {value(ranks['R1.2'])} | {value(ranks['R1.3'])} | {match.get('band','unknown')} | 检查{trace.get('considered',0)} / 接纳{trace.get('replacements',0)} |")
    lines+=['','## 七项重点回归','']
    for case in report['cases']:
        if case['songId'] not in REGRESSION_SONGS: continue
        target=case['originalTarget'].get('score')
        delta=target-case['pb'] if isinstance(target,(int,float)) and isinstance(case['pb'],(int,float)) else None
        decision=case['diagnostics']['R1.2-C']['decision']
        lines += [f"### {case['title']} · {case['canonicalChartId']}",'',
            f"caseId：`{case['caseId']}`；exactReviewKey：`{case['exactReviewKey']}`。",
            f"PB：{case['pb']}；原目标：{target}；分差：{delta}；皇冠：{case['crown']['display']}。",
            'R1.2处理：'+str(decision['priority'])+'；'+', '.join(decision['reasonCodes'])+'。','',
            '冻结人工意见（空值保留为未填写）：','']
        for key,value in case['feedback']['raw'].items():
            lines.append('- '+key+'：'+('未填写' if value is None else str(value)))
        lines+=['','| R1.3 独立信号 | 状态 | 依据/缺口 |','|---|---|---|']
        for key,label in (('skillStimulus','训练刺激'),('technicalRelevance','结构相关性'),
                          ('difficultyFit','难度适配'),('prerequisites','技术前提'),
                          ('ratingGrowthPotential','Rating成长'),('physicalTechnicalTrainingPotential','身体/技术训练潜力')):
            signal=case['r13Training'][key]
            detail=', '.join(signal['reasonCodes'])
            if 'proxy' in signal: detail+=f"；{signal['proxy']} = {signal.get('value')}（仅结构代理）"
            lines.append(f"| {label} | {signal['status']} | {detail} |")
        lines+=['','技术覆盖：'+case['r13TechnicalStatus']+'；'+
            '，'.join(key+'='+value['status'] for key,value in case['r13TechnicalCoverage'].items())+'。',
            '精确源哈希、覆盖限制与动作证据见同目录 comparison.json。','']
    lines+=['## 搜索池与限制','',
        '扩展池中的歌曲只供机器筛选与审计，不等于已经推荐。下表只列已经读取TJA的新候选。','',
        '| 歌曲 / 难度 | Canonical Chart ID | 六维匹配 | 结构 | 训练门槛 |',
        '|---|---|---|---|---|']
    for candidate in report['analyzedAlternatives']:
        lines.append(f"| [{candidate['title'].replace('|','/')} · {candidate['difficulty']}]({candidate['chartUrl']}) | {candidate['canonicalChartId']} | {candidate['sixDimensionMatch'].get('band','unknown')} | {candidate['technicalStatus']} | 独立个人技术参考/前提与B4证据未提供，不补造 |")
    lines+=['','## 验证边界','']+['- '+s for s in report['limitations']]
    lines+=['','完整输入引用、候选、特征及逐项拒绝原因见 comparison.json；Bot文本示例见 bot-preview.txt。','']
    return '\n'.join(lines)


def main():
    parser=argparse.ArgumentParser()
    for name in ('original','feedback','r12-report','r12-bundle','authority','cohort','center','tja-root','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--player-id',required=True)
    args=parser.parse_args();center=args.center.resolve();output=args.output.resolve();tja_root=args.tja_root.resolve()
    root=Path(__file__).resolve().parents[2]
    if output.is_relative_to(center) or output.is_relative_to(root): raise ValueError('Private output outside business/source trees required')
    output.mkdir(parents=True,exist_ok=True,mode=0o700);output.chmod(0o700)
    bootstrap(center,output)
    allowed=(center/'userdata'/args.player_id,center/'userdata/.taiko-publications'/args.player_id)
    def guard(event,values):
        if event in ('sqlite3.connect','socket.connect','socket.getaddrinfo','subprocess.Popen'):
            raise PermissionError('No DB/network/process access')
        if event=='open' and isinstance(values[0],(str,bytes)):
            path=Path(os.fsdecode(values[0])).resolve();mode,flags=values[1:3]
            if path.is_relative_to(center) or path.is_relative_to(tja_root):
                if (isinstance(mode,str) and any(x in mode for x in 'wax+')) or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
                    raise PermissionError('Business sources read-only')
            if path.is_relative_to(center/'userdata') and not any(path.is_relative_to(p) for p in allowed):
                raise PermissionError('Unauthorized other player input')
        if event in ('os.mkdir','os.remove','os.rename','os.rmdir') and isinstance(values[0],(str,bytes)):
            if Path(os.fsdecode(values[0])).resolve().is_relative_to(center): raise PermissionError('No business mutation')
    sys.addaudithook(guard)
    from taiko_store.publication import PublicationStore
    from taiko_bot.recommendation_pilot.review_adapter_r12 import digest,parse_owner_review
    from taiko_bot.recommendation_pilot.cohort import catalog_revision,load_artifact
    from taiko_bot.recommendation_pilot.cohort_evidence_r12 import evaluate_cohort
    from taiko_bot.recommendation_pilot.technical_features_r13 import extract_features
    from taiko_bot.recommendation_pilot.six_dimension import build_reference,chart_feature
    from taiko_bot.recommendation_pilot.six_dimension_r13 import match_candidate,rank_pool
    from taiko_bot.recommendation_pilot.training_match_r13 import evaluate_training_match
    from taiko_bot.recommendation_pilot.adaptive_bot_r13 import SCHEMA,prepare_adaptive,parse_adaptive_request,render_adaptive
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc
    from sakura_taiko_core.parser.tja_mapping import normalize_song_tja_mapping

    original=json.loads(args.original.read_text());prior=json.loads(args.r12_report.read_text())
    r12_bundle=json.loads(args.r12_bundle.read_text());authority=json.loads(args.authority.read_text())
    if original['player']['playerId']!=args.player_id: raise ValueError('Wrong authorized player')
    raw=args.feedback.read_text();known=datetime.fromtimestamp(args.feedback.stat().st_mtime,timezone.utc).isoformat()
    reviews=parse_owner_review(raw,original,known_at=known,original_markdown=args.original.with_suffix('.md').read_text())
    if len(reviews)!=25 or sha256(raw.encode()).hexdigest()!=prior['source']['feedbackSha256']:
        raise ValueError('Frozen feedback changed; do not silently reuse')
    if sha256(args.original.read_bytes()).hexdigest()!=prior['source']['originalSha256']:
        raise ValueError('Original review changed')
    current,capture_meta=capture(PublicationStore(center/'userdata',args.player_id))
    if capture_meta['scoreSha256']!=original['player']['scoreSha256'] or digest(current)!=r12_bundle['currentFingerprint']:
        raise ValueError('Frozen player input changed')
    paths={n:center/'songs'/n for n in ('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')}
    if (center/'songs/song_data_raw.json').exists(): paths['song_data_raw.json']=center/'songs/song_data_raw.json'
    revision=catalog_revision(paths)
    if revision!=r12_bundle['catalogRevision'] or authority['catalogRevision']!=original['catalog']['catalogRevision']:
        raise ValueError('Frozen catalog changed')
    now=datetime.now(timezone.utc);artifact=load_artifact(args.cohort)
    stats,songs_cfg,table=calc.build_all_stats_from_records(current['songs'],paths['rating_structured_with_ids.json'])
    defaults,_=calc.identity_inputs()
    song_features={(song['id'],song['level']):song for song in songs_cfg.values()}
    mapping=normalize_song_tja_mapping(json.loads((center/'songs/song_id2tjapath.json').read_text()))
    scores={}
    for record in current['songs']:
        try: key=(int(record['song_no']),int(record['level']));score=int(record['high_score'])
        except (KeyError,ValueError,TypeError): continue
        scores[key]=max(scores.get(key,0),score)
    feature_cache={};read_paths=set()
    def extract(key):
        if key in feature_cache: return feature_cache[key]
        chart=authority['charts'].get(f'{key[0]}:{key[1]}');feature=song_features.get(key)
        result=dict(status='unknown',reason='official_chart_or_mapping_missing',features={})
        relative=mapping.get(key[0])
        if chart and feature and relative and chart['policies']['cn_current_playable']['eligible']:
            path=(tja_root/relative).resolve()
            if path.is_relative_to(tja_root) and path.is_file():
                if path not in read_paths and len(read_paths)>=NEW_CHART_BUDGET+len(FOCUS):
                    raise ValueError('Bounded TJA file budget exceeded')
                with path.open('rb') as f: data=f.read(2*1024*1024+1)
                read_paths.add(path)
                result=extract_features(data,canonical_chart_id=chart['chartId'],
                    course={1:'Easy',2:'Normal',3:'Hard',4:'Oni',5:'Edit'}[key[1]],
                    expected_level=chart['officialStar'],expected_notes=int(feature['combo']))
        feature_cache[key]=result
        return result
    for key in FOCUS: extract(key)
    pools={};contexts={};player={};matches_by_mode={};analyzed=[];references={}
    for mode,previous in prior['modelOutputs'].items():
        basis=mode[4:] if mode.startswith('six:') else None
        if basis and basis!='rating':
            references[mode]=build_reference(stats,basis=basis,default_ids=defaults)
        player[mode]=dict(scope=dict(catalogRevision=authority['catalogRevision'],scoreRevision=capture_meta['scoreSha256']),
                          referenceCharts=[],sourceSemantics='PB snapshot; no verified technical attempts/assessments')
        trigger=(len(previous['R1.2-C'])<len(previous['M0']) or any(
            {'TRAINING_OR_TECHNICAL_LIMITATION','OWNER_ACTION_TOO_HIGH','OWNER_ACTION_TOO_LOW'}.intersection(
                row.get('refinement',{}).get('decision',{}).get('reasonCodes',[])) for row in previous['R1.2-C']))
        if not trigger or mode not in references: continue
        pool=deepcopy(calc.recommend_songs(stats,songs_cfg,table,best_key=basis,limit=60))
        for row in pool: row['score']=scores.get((row['song_id'],row['level']))
        pools[mode]=pool;contexts[mode]={};matches={}
        for row in pool:
            key=(row['song_id'],row['level']);chart=authority['charts'].get(f'{key[0]}:{key[1]}')
            if not chart or not chart['exists'] or not chart['policies']['cn_current_playable']['eligible']: continue
            features=chart_feature(song_features[key]) if key in song_features else None
            matching=match_candidate(references[mode],features,table,target_dimension=basis)
            matches[chart['chartId']]=matching
            contexts[mode][digest(row)]=dict(candidateSha256=digest(row),currentPB=row.get('score'),targetScore=row.get('target_score'),
                identity=dict(songId=key[0],level=key[1],canonicalChartId=chart['chartId']),
                scope=dict(canonicalChartId=chart['chartId'],catalogRevision=authority['catalogRevision'],
                    scoreRevision=capture_meta['scoreSha256'],targetDimension=basis,chartRevision='',sourceHash=''),
                availability='active',familyId=f'catalog-song:{defaults.get(key[0],key[0])}',sixDimensionMatch=matching,
                technicalFeatures=dict(status='unknown',reason='outside_bounded_TJA_selection'))
        matches_by_mode[mode]=matches
    # Round robin at most24 new charts across affected target dimensions. Prioritize
    # normalized feasible matches, but retain all60 diagnostics for recall audit.
    queues={mode:[row for row in rank_pool(pool,matches_by_mode[mode])
        if (row['song_id'],row['level']) not in {(r['song_id'],r['level']) for r in prior['modelOutputs'][mode]['M0']}
        and contexts[mode].get(digest(row),{}).get('sixDimensionMatch',{}).get('band') in ('matched','bounded-gap','lighter')]
        for mode,pool in pools.items()}
    chosen=set()
    while any(queues.values()) and len(chosen)<NEW_CHART_BUDGET:
        for mode,queue in queues.items():
            if not queue or len(chosen)>=NEW_CHART_BUDGET: continue
            row=queue.pop(0);key=(row['song_id'],row['level']);context=contexts[mode][digest(row)]
            structure=extract(key)
            context['technicalFeatures']=structure
            context['scope'].update(structure.get('binding',{}))
            if key not in chosen:
                analyzed.append(dict(title=row['title'],difficulty=key[1],canonicalChartId=context['scope']['canonicalChartId'],
                    chartUrl=f'https://fumen-database.com/song/{key[0]}-{key[1]}/',
                    sixDimensionMatch=context['sixDimensionMatch'],technicalStatus=structure['status']))
            chosen.add(key)
    # Share exact chart extraction across modes without re-reading/reinterpreting.
    for mode,entries in contexts.items():
        for context in entries.values():
            key=(context['identity']['songId'],context['identity']['level'])
            if key in feature_cache:
                context['technicalFeatures']=feature_cache[key]
                context['scope'].update(feature_cache[key].get('binding',{}))
    bundle=dict(schema=SCHEMA,currentFingerprint=digest(current),catalogRevision=revision,knownAt=known,
                r12Contexts=r12_bundle['contexts'],candidateContexts=contexts,playerEvidence=player)
    write_private(output/'discovery-bundle.json',bundle)
    runs={};previews=[]
    labels={'stamina':'体力','speed':'高速处理','rhythm':'节奏处理','complex':'复合处理','accuracy_power':'精度力','daigouryoku':'大歌力'}
    for mode,previous in prior['modelOutputs'].items():
        tail=('综合' if mode=='six:rating' else '专项 '+labels[mode[4:]] if mode.startswith('six:') else
              {'goku':'冲分 极','jinya':'冲分 金雅','full_combo':'皇冠 FC','dondaful':'皇冠 DF'}[mode])
        request=parse_adaptive_request('试点 R1.3 '+tail)
        result,status=prepare_adaptive(previous['M0'],current=current,catalog_revision=revision,request=request,
            bundle_path=output/'discovery-bundle.json',candidate_pool=pools.get(mode,[]),as_of=now)
        if status!='DISCOVERY_BOUND' or result['models']['M0']!=previous['M0'] or result['models']['R1.2']!=previous['R1.2-C']:
            raise ValueError('M0/R1.2 comparison drift')
        runs[mode]=result;previews.append(render_adaptive(result,request))
    cases=[]
    for original_case in prior['cases']:
        case=deepcopy(original_case);key=(case['songId'],case['difficulty']);mode=case['mode'];basis=mode[4:] if mode.startswith('six:') else None
        feature=chart_feature(song_features[key]) if key in song_features else None
        matching=match_candidate(references.get(mode),feature,table,target_dimension=basis)
        structure=feature_cache.get(key,dict(status='unknown',reason='not_requested',features={}))
        scope=dict(canonicalChartId=case['canonicalChartId'],catalogRevision=authority['catalogRevision'],
            scoreRevision=capture_meta['scoreSha256'],targetDimension=basis,**{k:v for k,v in structure.get('binding',{}).items() if k!='canonicalChartId'})
        training=evaluate_training_match(dict(scope=scope,technicalFeatures=structure),target_dimension=basis,
                                         player_evidence=player[mode],as_of=now)
        case.update(r13SixDimension=matching,r13Training=training,
            r13TechnicalStatus=structure['status'],
            r13TechnicalCoverage={name:dict(status=f['status'],coverage=f['coverage'],limitations=f['limitations']) for name,f in structure['features'].items()},
            r13Ranks={model:next((i for i,row in enumerate(run,1) if (row['song_id'],row['level'])==key),None)
                      for model,run in runs[mode]['models'].items()},
            cohortAudit=evaluate_cohort(case['models']['M0'],artifact=artifact,as_of=now))
        negative=(case['feedback']['target_assessment']['value']=='too_high'
                  or case['feedback']['technical_mismatch']['value']=='prerequisite_missing'
                  or case['feedback']['training_value']['value']=='insufficient')
        case['regression']=dict(knownFeedbackVeto=negative,
            vetoPreserved=not negative or all(case['r13Ranks'][m] is None for m in ('R1.2','R1.3')),
            semantics='Exact development-case rule regression, not a learned chart label')
        if not case['regression']['vetoPreserved']: raise ValueError('Known exact-case veto regressed')
        cases.append(case)
    portable=dict(schema='bot-r1.3-bounded-development-replay/1',exactReviewCases=len(cases),
        cohortCharts=artifact.diagnostics()['chartCount'],cohortEligibleCharts=0,
        readTjaFiles=len(read_paths),alternativeChartBudget=NEW_CHART_BUDGET,analyzedAlternativeCharts=len(chosen),
        models={model:dict(retainedReviewedCases=sum(c['r13Ranks'][model] is not None for c in cases),
            replacements=sum(r['discovery']['replacements'] for r in runs.values()) if model=='R1.3' else 0)
            for model in ('M0','R1.2','R1.3')},
        searchedModes=sum(r['discovery'].get('considered',0)>0 for r in runs.values()),
        consideredCandidates=sum(r['discovery'].get('considered',0) for r in runs.values()),
        sixDimensionPools={mode:dict(candidateCount=len(pool),
            normalizedBands=dict(Counter(match['band'] for match in matches_by_mode[mode].values())),
            changedRank=sum((row['song_id'],row['level'])!=(ranked['song_id'],ranked['level'])
                for row,ranked in zip(pool,rank_pool(pool,matches_by_mode[mode]))),
            semantics='Candidate order comparison, not recommendation quality improvement') for mode,pool in pools.items()},
        rejectionCounts=dict(Counter(code for r in runs.values() for d in r['discovery'].get('decisions',[]) if not d['eligible'] for code in d['reasonCodes'])),
        featureCoverage={name:dict(Counter(f['features'][name]['status'] for f in feature_cache.values() if name in f['features']))
                         for name in ('color_runs','grid_runs','local_density','tempo_timeline','sustained_load')},
        evidenceLimits=dict(heldoutCases=0,generalizationImprovement=None,readyNowSuccessRate=None,
            semantics='Known-owner development regression; no new interest/exposure model'))
    report=dict(schema='bot-r1.3-private-replay/1',generatedAt=now.isoformat(),
        source=dict(baseSha='fa31c8390004e2bddcea9f7a0e3bdb699ab6a6b3',generatorSha256=sha256(Path(__file__).read_bytes()).hexdigest(),
            feedbackSha256=sha256(raw.encode()).hexdigest(),r12ReportSha256=sha256(args.r12_report.read_bytes()).hexdigest(),player=capture_meta),
        aggregate=portable,cases=cases,runs=runs,analyzedAlternatives=analyzed,
        technicalFeatures={f'{k[0]}:{k[1]}':v for k,v in feature_cache.items()},
        recallPools=pools,rankedPools={mode:rank_pool(pool,matches_by_mode[mode]) for mode,pool in pools.items()},limitations=[
            '本轮未开发兴趣/偏好/曝光惩罚；R1.2既有处理仅作冻结对照与种子结果。',
            '已知25条反馈全部为开发集。替代接纳数、顺序变化和回归一致不等于泛化质量提高。',
            '结构提取受限于显式映射与支持的命令。分支/多人等未知；逐小节变拍使用严格验证后的源拍号，小节中途变拍或无法验证时Unknown。',
            '一秒密度峰值、小节平均、连续结构都是记谱观察，不证明具体手法或身体负荷。',
            '归一化实验阈值复用Core同量纲，目标维度与其他维度瓶颈分开；不修改Rating公式。',
            '当前只注册体力、高速、复合的结构代理；其他训练语义、冲分/皇冠替代的专用证据提供者未知。',
            '真实输入仅PB快照，没有经独立核验的个人技术参考/前提和专用B4动作证据，不伪造替代候选资格。',
            '743张真实Cohort仍未通过契约，群体分布与校准unavailable，群体组件保持M0；不反推成功概率。',
            '原185条评价不重新导入或覆盖，原25条只精确关联一次；真实试打、泛化及训练收益尚待验证。'])
    if catalog_revision(paths)!=revision: raise ValueError('Catalog changed during replay')
    write_private(output/'comparison.json',report);write_private(output/'owner-review-comparison.md',render(report))
    write_private(output/'aggregate.json',portable);write_private(output/'bot-preview.txt','\n\n'.join(previews))
    print(json.dumps(portable,ensure_ascii=False))


if __name__=='__main__': main()
