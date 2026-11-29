"""Private R1.6 replay of frozen R1.5 pools; no Cohort export or chart scan."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_owner_review import bootstrap, capture
from evaluate_r12 import write_private

MODELS = ('M1', 'M2', 'M3')
FOCUS = ('song:765:course:5', 'song:1450:course:5', 'song:60:course:4', 'song:736:course:5')


def capture_frozen(store, expected):
    """Read only the recorded immutable commit, under an existing read lease.

    A normal live update may advance current during development. That must not
    change comparison inputs. This neither adopts nor recovers a publication,
    enumerates histories, or copies score objects into the report directory.
    """
    from taiko_store.reader import ScoreReadView
    publication=expected.get('publication',{})
    commit=publication.get('commitId')
    if not isinstance(commit,str) or not re.fullmatch(r'[a-f0-9]{32}',commit):
        raise ValueError('Invalid recorded frozen publication identity')
    if expected.get('playerId') != store.identity:
        raise ValueError('Frozen publication belongs to another player')
    with (store.base/'lock').open('rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        if (store.base/'pending.json').exists():
            raise ValueError('Publication pending; no recovery permitted')
        store._mode,store._lease_token='shared',object()
        try:
            manifest=store._read_json(store.commits/(commit+'.json'))
            store._validate_manifest(manifest)
            view=ScoreReadView(store,manifest,store._lease_token)
            if view.publication != publication:
                raise ValueError('Frozen commit does not match recorded publication')
            raw=view.current_raw()
            if sha256(raw).hexdigest()!=expected['scoreSha256']:
                raise ValueError('Frozen score bytes differ from recorded input')
            times=view.file_times('current')
            if times!=expected['fileTimes']:
                raise ValueError('Frozen source observation times changed')
            return view.decoded(),dict(deepcopy(expected),
                captureMode='recorded-immutable-publication-read-only')
        finally:
            store._mode,store._lease_token=None,None


def rank(rows, chart, canonical):
    return next((i for i, row in enumerate(rows, 1) if canonical(row) == chart), None)


def types(rows):
    return dict(Counter(str(row.get('target_key') or row.get('weak_dimension') or 'six_dimension') for row in rows))


def show(value):
    return '—' if value is None else str(value).replace('|', '/')


def render(report):
    c = report['coverage']
    lines = ['# BOT-R1.6 真实歌曲对照', '',
        '复用原25条评价，精确关联原案例，不要求重填。这是已知开发集回归，不是独立效果验证。',
        '候选、Cohort、技术证据均复用冻结 R1.5 输入；没有重新扫描曲库或导出群体。个人目标实验使用现有 Core 预测器，保持 B4 专用门槛。', '',
        '| 模型 | 全池参与谱面 | 展示参与谱面 | 相对R1.5展示排名变化项次 | 全池新日常目标（降低/提高） | 展示新日常目标（降低/提高） | 最终A组（Ready/Stretch） |',
        '|---|---:|---:|---:|---|---|---|']
    for model, stats in c['models'].items():
        lines.append(f"| {model} | {stats['participatingCharts']} | {stats['selectedParticipatingCharts']} | {stats['selectedRankChangedVsR15']} | {stats['targetsChanged']}（{stats['calibrationDirections'].get('lower',0)}/{stats['calibrationDirections'].get('higher',0)}） | {stats['selectedCalibrationCount']}（{stats['selectedCalibrationDirections'].get('lower',0)}/{stats['selectedCalibrationDirections'].get('higher',0)}） | {stats['priorityCount']}（{stats['priorityReadiness'].get('ready_now',0)}/{stats['priorityReadiness'].get('reasonable_stretch',0)}） |")
    lines += ['', '## 各冻结版本到 R1.6 的最终展示变化', '',
              '| 对照版本 | R1.6模型 | 排名变化项次 | 新增 / 移出项次 |', '|---|---|---:|---|']
    for version,models in c['versionComparisons'].items():
        for model,stats in models.items():
            lines.append(f"| {version} | {model} | {stats['rankChanged']} | {stats['added']} / {stats['removed']} |")
    lines += ['', '## 原25条逐项回归', '',
        '| 歌曲 / 谱面 | PB / 原目标 | Q25 / Q50 / Q75 | PB位置 / 目标位置 | 个人目标判断 | M0 / R1.3 / R1.4-M3 / R1.5-M3 / R1.6-M3 |',
        '|---|---|---|---|---|---|']
    for case in report['cases']:
        context = case['targetContextR16']
        quantiles = ' / '.join(show(context.get(k)) for k in ('q25', 'q50', 'q75'))
        positions = context['currentPosition']['band']+' / '+context['targetPosition']['band']
        ranks = ' / '.join(show(case['comparisonRanks'][name]) for name in ('M0', 'R13', 'R14-M3', 'R15-M3', 'R16-M3'))
        lines.append(f"| [{show(case['title'])} · {case['canonicalChartId']}]({case['chartUrl']}) | {show(case['pb'])} / {show(case['originalTarget'].get('score'))} | {quantiles} | {positions} | {context['personalAssessment']} | {ranks} |")
    lines += ['', '排名空缺表示未展示；全池名次、排除原因及每个 M1/M2/M3 输出见 JSON。群体高低位置不等于个人目标过高/过低。', '',
              '## 各模式 Top20 变化', '', '| 模式 | 模型 | 新增 / 移出 | 个人偏高 / 偏低 / 合理 / 未知 | 类型覆盖 |',
              '|---|---|---|---|---|']
    for mode, models in report['deltas'].items():
        for model, delta in models.items():
            flags = delta['personalAssessments']
            lines.append(f"| {mode} | {model} | {len(delta['added'])} / {len(delta['removed'])} | "+' / '.join(str(flags.get(k,0)) for k in ('too_high','too_low','reasonable','unknown'))+f" | {len(delta['selectedTypeCoverage'])} |")
    lines += ['', '## 限制', '']+['- '+value for value in report['limitations']]
    return '\n'.join(lines)+'\n'


def render_selected(report, canonical):
    lines=['# BOT-R1.6 最终 Top20 与独立日常目标', '',
           '每个入口先评价完整池；M1/M3再组合，M2保留原顺序以隔离目标实验。以下排名对照同一输入的冻结R1.5。', '']
    for mode,run in report['runs'].items():
        for model in MODELS:
            old=report['previousModels'][mode]['R15'][model]
            lines += [f'## {mode} · {model}', '',
                '| 新排名 / 旧排名 | 真实歌曲 · 谱面 | PB / 原目标 | PB位置 / 目标位置 | 个人判断 / 日常建议 |',
                '|---|---|---|---|---|']
            for index,row in enumerate(run['models'][model],1):
                chart=canonical(row);ctx=row['targetContextR16']
                calibration=ctx.get('calibration') if model in ('M2','M3') else None
                daily=calibration['suggestedTargetScore'] if calibration else None
                url=f"https://viewer.sakura-bot.cn/songs/{row['song_id']}?difficulty={row['level']}"
                lines.append(f"| {index} / {show(rank(old,chart,canonical))} | [{show(row.get('title'))} · {chart}]({url}) | {show(ctx['currentPB'])} / {show(ctx['originalTargetScore'])} | {ctx['currentPosition']['band']} / {ctx['targetPosition']['band']} | {ctx['personalAssessment']} / {show(daily)} |")
            lines += ['', 'A组具体动作：']
            priority=run['audit'][model]['priority']
            if not priority:
                lines += ['空组。']
            for row in priority:
                lines.append(f"- {show(row.get('title'))} · {canonical(row)}；目标 {show(row.get('target_score'))}；{row['actionability']['readiness']}；{row.get('actionRole','original_goal')}")
            lines.append('')
    return '\n'.join(lines)+'\n'


def main():
    parser = argparse.ArgumentParser()
    for name in ('center', 'r15-bundle', 'r15-report', 'r13-bundle', 'authority', 'original', 'feedback', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--player-id', required=True)
    parser.add_argument('--r14-report', type=Path)
    parser.add_argument('--frozen-publication', action='store_true',
        help='Read the exact immutable Publication recorded by R1.5 instead of live current')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    center, out = args.center.resolve(), args.output.resolve()
    if out.is_relative_to(root) or out.is_relative_to(center):
        raise ValueError('Private output outside source/business trees required')
    out.mkdir(parents=True, exist_ok=True, mode=0o700); out.chmod(0o700)
    bootstrap(center, out)
    authorized = (center/'userdata'/args.player_id, center/'userdata/.taiko-publications'/args.player_id)
    def guard(event, values):
        if event in ('sqlite3.connect', 'socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
            raise PermissionError('No DB/network/process')
        if event == 'open' and isinstance(values[0], (str, bytes)):
            path = Path(os.fsdecode(values[0])).resolve(); mode, flags = values[1:3]
            if path.is_relative_to(center/'userdata') and not any(path.is_relative_to(p) for p in authorized):
                raise PermissionError('Other player forbidden')
            if path.is_relative_to(center) and ((isinstance(mode,str) and any(c in mode for c in 'wax+')) or flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)):
                raise PermissionError('Business writes forbidden')
    sys.addaudithook(guard)
    from taiko_store.publication import PublicationStore
    from taiko_bot.recommendation_pilot.cohort import catalog_revision
    from taiko_bot.recommendation_pilot.review_adapter_r12 import digest, parse_owner_review
    from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
    from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16
    from taiko_bot.recommendation_pilot.personal_prediction_r16 import generate_context
    from taiko_bot.recommendation_pilot.target_context_r16 import assess_target
    from taiko_bot.recommendation_pilot.cohort_bot_r16 import SCHEMA, parse_cohort_request, prepare_cohort, render_cohort
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, score_estimator
    old_bundle = json.loads(args.r15_bundle.read_text())
    prior = json.loads(args.r15_report.read_text())
    r13bundle = json.loads(args.r13_bundle.read_text())
    original = json.loads(args.original.read_text()); authority = json.loads(args.authority.read_text())
    if original['player']['playerId'] != args.player_id:
        raise ValueError('Wrong authorized player')
    raw = args.feedback.read_text()
    if sha256(raw.encode()).hexdigest() != prior['source']['feedbackSha256']:
        raise ValueError('Owner feedback changed')
    reviews = parse_owner_review(raw, original,
        known_at=datetime.fromtimestamp(args.feedback.stat().st_mtime, timezone.utc).isoformat(),
        original_markdown=args.original.with_suffix('.md').read_text())
    if len(reviews) != 25:
        raise ValueError('Exactly25 original cases required')
    store=PublicationStore(center/'userdata', args.player_id)
    current, meta = (capture_frozen(store,prior['source']['player']) if args.frozen_publication else capture(store))
    fingerprint = digest(current)
    if (meta['scoreSha256'] != original['player']['scoreSha256']
            or fingerprint != old_bundle['currentFingerprint'] or fingerprint != r13bundle['currentFingerprint']):
        raise ValueError('Frozen authorized input changed')
    paths = {n:center/'songs'/n for n in ('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')}
    if (center/'songs/song_data_raw.json').exists():
        paths['song_data_raw.json'] = center/'songs/song_data_raw.json'
    revision = catalog_revision(paths)
    if revision != old_bundle['catalogRevision'] or revision != r13bundle['catalogRevision']:
        raise ValueError('Frozen catalog changed')
    if any(v.get('catalogRevision') != authority['catalogRevision'] for v in prior['mapping']['charts'].values() if v.get('canonicalChartId')):
        raise ValueError('Authority differs from frozen logical mapping')
    source_hashes = prior['mapping'].get('provenance',{}).get('inputHashes',{})
    if args.r14_report:
        r14_raw = args.r14_report.read_bytes()
        if sha256(r14_raw).hexdigest() != prior['source']['r14ReportSha256']:
            raise ValueError('Original R1.4 source report changed')
        source_hashes = json.loads(r14_raw)['mapping'].get('provenance',{}).get('inputHashes',source_hashes)
    authority_hash = source_hashes.get(str(args.authority)) or source_hashes.get(str(args.authority.resolve()))
    if authority_hash and authority_hash != sha256(args.authority.read_bytes()).hexdigest():
        raise ValueError('Authority bytes differ from existing source hash')
    # Reuse original case bindings even when this chart was absent from the
    # Cohort package or from the later bounded R1.3 candidate extraction.
    originals = {case['caseId']:case for case in original['cases']}
    original_sources = {}
    for mode_contexts in r13bundle.get('r12Contexts',{}).values():
        for context in mode_contexts.values():
            scope = context.get('scope',{}); original_case = originals.get(scope.get('caseId'))
            if (not original_case or context.get('candidateSha256') != digest(original_case['models']['M0'])
                    or scope.get('canonicalChartId') != original_case['canonicalChartId']
                    or scope.get('exactReviewKey') != original_case['exactReviewKey']
                    or scope.get('scoreRevision') != meta['scoreSha256']
                    or scope.get('catalogRevision') != authority['catalogRevision']):
                continue
            binding = context.get('chartBinding') or context.get('chartIdentity') or scope
            if binding.get('canonicalChartId') == scope['canonicalChartId'] and binding.get('sourceHash'):
                original_sources[scope['canonicalChartId']] = binding
    now = datetime.now(timezone.utc)
    cutoff = datetime.fromtimestamp(meta['fileTimes']['mtime'], timezone.utc)
    modes, runs, deltas, version_deltas, prediction_diagnostics = {}, {}, {}, {}, []
    prediction_count = 0
    for mode, frozen in old_bundle['modes'].items():
        baseline = prior['runs'][mode]['models']['M0']
        if digest(baseline) != frozen['baselineHash']:
            raise ValueError('Frozen baseline binding changed')
        entry = deepcopy(frozen)
        personal, metadata = {}, {}
        all_rows = {canonical(r):r for r in entry['candidatePool']}
        all_rows.update({canonical(r):r for r in baseline})
        contexts = {c['scope']['canonicalChartId']:c for c in r13bundle['candidateContexts'].get(mode,{}).values()}
        for chart, row in all_rows.items():
            key = f"{row['song_id']}:{row['level']}"
            authority_chart = authority['charts'].get(key, {})
            if authority_chart.get('chartId') == chart:
                metadata[chart] = dict(course=row['level'], star=authority_chart.get('officialStar'),
                                       familyId=authority_chart['songId'])
                if mode.startswith('six:') and mode != 'six:rating':
                    metadata[chart]['targetDimension'] = mode[4:]
        if mode in ('goku', 'jinya'):
            for row in baseline:
                chart = canonical(row)
                if row.get('is_unplayed') is True or type(row.get('score')) is not int or type(row.get('target_score')) is not int:
                    continue
                if prediction_count >= 40:
                    break
                key = f"{row['song_id']}:{row['level']}"
                authority_chart = authority['charts'].get(key, {})
                bound = prior['mapping']['charts'].get(key, {})
                technical_scope = contexts.get(chart, {}).get('scope', {})
                original_scope = original_sources.get(chart,{})
                source = bound.get('sourceHash') or technical_scope.get('sourceHash') or original_scope.get('sourceHash')
                active = authority_chart.get('policies',{}).get('cn_current_playable',{}).get('eligible') is True
                if not source or not active or authority_chart.get('chartId') != chart:
                    reasons = []
                    if not source: reasons.append('current_source_scope_unknown_after_r15_r13_r12_lookup')
                    if not active: reasons.append('current_playable_availability_unknown')
                    if authority_chart.get('chartId') != chart: reasons.append('canonical_authority_scope_unknown')
                    prediction_diagnostics.append(dict(mode=mode,canonicalChartId=chart,status='unavailable',reasonCodes=reasons))
                    continue
                scope = dict(profile=fingerprint,region='CN',canonicalChartId=chart,
                    catalogRevision=authority['catalogRevision'],sourceHash=source,
                    chartRevision=bound.get('chartRevision') or technical_scope.get('chartRevision') or original_scope.get('chartRevision'),
                    scoreRevision=meta['scoreSha256'],portfolioRevision=fingerprint,availability='active')
                personal[chart] = generate_context(row,current['songs'],calculator=calc,estimator=score_estimator,
                    scope=scope,feature_cutoff=cutoff,as_of=now)
                prediction_count += 1
                prediction_diagnostics.append(dict(mode=mode,canonicalChartId=chart,status='generated',
                    diagnostics=personal[chart]['diagnostics']))
        entry.update(personalByChart=personal,metadataByChart=metadata)
        modes[mode] = entry
        run = run_models_r16(baseline,candidate_pool=entry['candidatePool'],r13_rows=entry['r13Rows'],
            evidence_by_chart=entry['evidenceByChart'],technical_by_chart=entry['technicalByChart'],
            personal_by_chart=personal,metadata_by_chart=metadata,as_of=now)
        if run['models']['M0'] != baseline or run['models']['R13'] != entry['r13Rows']:
            raise ValueError('Frozen model drift')
        runs[mode] = run; deltas[mode] = {}; version_deltas[mode] = {}
        for model in MODELS:
            previous = prior['runs'][mode]['models'][model]
            selected = run['models'][model]
            priority = run['audit'][model]['priority']
            if 2*sum(r['actionability']['readiness']=='ready_now' for r in priority) < len(priority):
                raise ValueError('Final A group violates unchanged B4 minimum')
            if any(row.get('target_score') != all_rows[canonical(row)].get('target_score') for row in selected):
                raise ValueError('Original selected target changed')
            old_ids = [canonical(r) for r in previous]; new_ids = [canonical(r) for r in selected]
            full = run['evaluatedModels'][model]
            deltas[mode][model] = dict(added=[c for c in new_ids if c not in old_ids],
                removed=[c for c in old_ids if c not in new_ids],
                selectedRankChanged=sum(a!=b for a,b in zip(old_ids,new_ids))+abs(len(old_ids)-len(new_ids)),
                personalAssessments=dict(Counter(r.get('targetContextR16',{}).get('personalAssessment','unknown') for r in full)),
                selectedTypeCoverage=types(selected),previousTypeCoverage=types(previous),
                fullTypeCoverage=types(full))
            version_deltas[mode][model] = {}
            frozen_versions = dict(M0=baseline,R13=entry['r13Rows'],
                R14=prior['previousModels'][mode][model],R15=previous)
            for version,old_rows in frozen_versions.items():
                old_charts=[canonical(r) for r in old_rows]
                version_deltas[mode][model][version] = dict(
                    rankChanged=sum(a!=b for a,b in zip(old_charts,new_ids))+abs(len(old_charts)-len(new_ids)),
                    added=[c for c in new_ids if c not in old_charts],
                    removed=[c for c in old_charts if c not in new_ids])
    bundle = dict(schema=SCHEMA,currentFingerprint=fingerprint,catalogRevision=revision,generatedAt=now.isoformat(),modes=modes)
    write_private(out/'cohort-bundle.json',bundle)
    labels={'stamina':'体力','speed':'高速处理','rhythm':'节奏处理','complex':'复合处理','accuracy_power':'精度力','daigouryoku':'大歌力'}
    previews=[]
    for mode,run in runs.items():
        tail=('综合' if mode=='six:rating' else '专项 '+labels[mode[4:]] if mode.startswith('six:') else
              {'goku':'冲分 极','jinya':'冲分 金雅','full_combo':'皇冠 FC','dondaful':'皇冠 DF'}[mode])
        for model in MODELS:
            request=parse_cohort_request('试点 R1.6 '+model+' '+tail)
            actual,status,refs=prepare_cohort(run['models']['M0'],current=current,catalog_revision=revision,
                request=request,bundle_path=out/'cohort-bundle.json',as_of=now)
            if status!='R16_BOUND' or actual['models']!=run['models']:
                raise ValueError('Bot bridge differs from evaluation: '+mode+' '+model+' '+status)
            previews.append(render_cohort(actual,request,status=status,references=refs))
    review_keys={(r['scope']['caseId'],r['scope']['exactReviewKey'],r['scope']['canonicalChartId']) for r in reviews}
    cases=[]
    for old in prior['cases']:
        case=deepcopy(old); mode=case['mode']; chart=case['canonicalChartId']
        if (case['caseId'],case['exactReviewKey'],chart) not in review_keys:
            raise ValueError('Owner case mismatch')
        row=next(r for r in runs[mode]['models']['M0'] if canonical(r)==chart)
        case['targetContextR16']=assess_target(row,modes[mode]['evidenceByChart'].get(chart),
            modes[mode]['personalByChart'].get(chart),as_of=now)
        case['r16Ranks']={m:rank(rows,chart,canonical) for m,rows in runs[mode]['models'].items()}
        case['r16FullPoolRanks']={m:rank(rows,chart,canonical) for m,rows in runs[mode]['evaluatedModels'].items()}
        case['comparisonRanks']=dict(M0=case['r16Ranks']['M0'],R13=case['r16Ranks']['R13'],
            **{'R14-M3':case['ranks'].get('M3'),'R15-M3':case['r15Ranks']['M3'],'R16-M3':case['r16Ranks']['M3']})
        case['r16Rows']={m:next((r for r in rows if canonical(r)==chart),None) for m,rows in runs[mode]['evaluatedModels'].items()}
        if case['ranks'].get('R13') is None and case['r16FullPoolRanks']['M3'] is not None:
            raise ValueError('R1.3 original veto resurrected in M3')
        cases.append(case)
    if len(cases)!=25 or len({c['caseId'] for c in cases})!=25:
        raise ValueError('Exact25 unique regression cases required')
    def union(model,field):
        return len({chart for run in runs.values() for chart in run['audit'][model].get(field,[])})
    aggregates={}
    for model in MODELS:
        priorities=[r for run in runs.values() for r in run['audit'][model]['priority']]
        directions=Counter()
        selected_directions=Counter()
        for run in runs.values():
            for row in run['audit'][model]['calibrationActions']:
                calibration=row.get('targetContextR16',{}).get('calibration')
                if calibration: directions[calibration['direction']]+=1
            for row in run['audit'][model]['selectedCalibrationActions']:
                calibration=row.get('targetContextR16',{}).get('calibration')
                if calibration: selected_directions[calibration['direction']]+=1
        aggregates[model]=dict(**{f:union(model,f) for f in ('participatingCharts','selectedParticipatingCharts','targetAssessmentCharts')},
            selectedRankChangedVsR15=sum(deltas[mode][model]['selectedRankChanged'] for mode in runs),
            targetsChanged=sum(r['audit'][model]['targetsChanged'] for r in runs.values()),
            calibrationDirections=dict(directions),priorityCount=len(priorities),
            selectedCalibrationCount=sum(selected_directions.values()),
            selectedCalibrationDirections=dict(selected_directions),
            priorityReadiness=dict(Counter(r['actionability']['readiness'] for r in priorities)),
            personalAssessments=dict(sum((Counter(deltas[mode][model]['personalAssessments']) for mode in runs),Counter())),
            top20Added=sum(len(deltas[mode][model]['added']) for mode in runs),
            top20Removed=sum(len(deltas[mode][model]['removed']) for mode in runs))
    version_aggregates={version:{model:dict(
        rankChanged=sum(version_deltas[mode][model][version]['rankChanged'] for mode in runs),
        added=sum(len(version_deltas[mode][model][version]['added']) for mode in runs),
        removed=sum(len(version_deltas[mode][model][version]['removed']) for mode in runs))
        for model in MODELS} for version in ('M0','R13','R14','R15')}
    coverage=dict(inputCharts=prior['coverage']['inputCharts'],validDistributions=prior['coverage']['validDistributions'],
        exactOwnerCases=25,personalPredictionsGenerated=prediction_count,models=aggregates,
        versionComparisons=version_aggregates,
        previousR15=prior['coverage']['models'],
        semantics='Distinct chart participation; changes and personal flags are development experiments, not outcome rates')
    limitations=[
        'M0、R1.3、R1.4、R1.5 均冻结；相同玩家、成绩、曲库及完整候选池用于本轮对照。',
        '如运行期间线上成绩自然更新，可只读复现原记录的不可变Publication；本报告不因此切换到新成绩。线上Bot仍对当前输入执行原指纹校验。',
        'Cohort 为真实单中心匿名 PB 观测，沿用 R1.5 逻辑身份与近邻 Rating 参考；不等于个人下一次演奏预测。',
        '个人预测仅覆盖原冲分入口最多40个已玩候选，复用正式 Core estimator；未覆盖项保持未知，不代表不可达。',
        '预测排除目标谱面身份；输入截止时间为 Publication 文件观测时间，不是实际演奏时间。B4 新鲜度、样本和可靠性门槛不变。',
        '偏低判据是正向分差低于个人稳定提升空间四分之一的显式实验策略，未由25条反馈拟合，也未验证效果。',
        '日常建议独立保留，Bot原目标不改。没有合格个人预测时仅展示群体位置，不用Q50替换目标。',
        '多样性是质量层内的确定性组合策略，不保证训练收益；群体位置不能单独给出Ready-Now。',
        '原25条为已知开发集，人工合理性不等于达成率；排名或A组变化不证明独立泛化改善。',
        '未生成多Rating中心或反向达标玩家分布；缺少CI、源时区和皇冠统计仍保持未知。']
    report=dict(schema='bot-r1.6-private-comparison/1',generatedAt=now.isoformat(),coverage=coverage,
        runs=runs,deltas=deltas,versionDeltas=version_deltas,cases=cases,ratingQuery=prior['ratingQuery'],limitations=limitations,
        personalPredictionDiagnostics=prediction_diagnostics,
        previousModels={mode:dict(M0=prior['runs'][mode]['models']['M0'],R13=prior['runs'][mode]['models']['R13'],
            R14=prior['previousModels'][mode],R15=prior['runs'][mode]['models']) for mode in runs},
        source=dict(parentSha='e0491711d9cc31d9c4caad72269f7c1a3f2fcbc3',player=meta,
            readMode='frozen_historical_publication' if args.frozen_publication else 'live_current_publication',
            feedbackSha256=sha256(raw.encode()).hexdigest(),r15ReportSha256=sha256(args.r15_report.read_bytes()).hexdigest(),
            r15BundleSha256=sha256(args.r15_bundle.read_bytes()).hexdigest(),authoritySha256=sha256(args.authority.read_bytes()).hexdigest(),
            generatorSha256=sha256(Path(__file__).read_bytes()).hexdigest()))
    if catalog_revision(paths)!=revision:
        raise ValueError('Catalog changed during replay')
    write_private(out/'comparison.json',report); write_private(out/'coverage.json',coverage)
    write_private(out/'owner-review-comparison.md',render(report)); write_private(out/'bot-preview.txt','\n\n'.join(previews))
    write_private(out/'top20-model-comparison.md',render_selected(report,canonical))
    focus=dict(report,cases=[case for case in cases if case['canonicalChartId'] in FOCUS])
    write_private(out/'focus-regression.md',render(focus).replace('## 原25条逐项回归','## 四首重点逐项回归'))
    print(json.dumps(coverage,ensure_ascii=False))


if __name__=='__main__':
    main()
