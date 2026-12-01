"""Private R1.5 replay: current Bot Rating, logical IDs, recall before truncation."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_owner_review import bootstrap, capture
from evaluate_r12 import write_private


def render(report):
    coverage = report['coverage']
    rating = report['ratingQuery']
    lines = ['# BOT-R1.5 真实歌曲对照', '',
        '原25条评价仅作精确开发集回归，不要求重新填写；不代表泛化、接受率或成功率。',
        '采用 songId + course 逻辑身份，双方 Revision 保留追溯，不要求相等。',
        f"当前 Bot Rating：{rating['botRating']:.6f}；源中心：{rating['agentRatingCenter']:.6f}；距离：{rating['ratingDistance']:.6f}；bandwidth：{rating['bandwidth']}。",
        '分位数为真实原始观测；未重算群体 Rating、未重加权、未插值。源中心只作为近邻参考。', '',
        '| 阶段 | 数量 |', '|---|---:|']
    for key in ('inputCharts', 'logicalIdentityMapped', 'validDistributions', 'quarantinedCharts',
                'eligiblePoolIntersection', 'frozenM0Intersection', 'r14VerifiedIntersection'):
        lines.append(f'| {key} | {coverage[key]} |')
    lines += ['', '| 模型 | 全池实际参与谱面 | 最终展示参与谱面 | 全池目标位置评估 | 排名变化项次 | 新数值目标 |',
              '|---|---:|---:|---:|---:|---:|']
    for model, row in coverage['models'].items():
        lines.append(f"| {model} | {row['participatingCharts']} | {row['selectedParticipatingCharts']} | {row['targetAssessmentCharts']} | {row['rankChanged']} | {row['targetsChanged']} |")
    lines += ['', '全池参与要求实际比较 PB 或数值目标，单纯附带分布不计入。最终展示在计算完成后截20，再每页5首；皇冠不借普通分数分布改变评价。',
              'M3 新召回项标记为普通候选参考；训练证据未知不等于可执行训练替代，也不会加入 A 组。', '',
              '## 原25条对照', '', '| 歌曲 / 谱面 | PB | 原目标 | Q25 / Q50 / Q75 | PB位置 / 目标位置 | M0 / M1 / M2 / M3 排名 |',
              '|---|---:|---:|---|---|---|']
    for case in report['cases']:
        q = case['cohortR15']; d = q.get('distribution')
        distribution = f"{d['q25']:,} / {d['q50']:,} / {d['q75']:,}" if d else 'unavailable'
        def position(key):
            return (q.get(key) or {}).get('band') or 'unknown'
        ranks = ' / '.join(str(case['r15Ranks'][m] or '未展示') for m in ('M0', 'M1', 'M2', 'M3'))
        target = case['originalTarget'].get('score')
        lines.append(f"| [{case['title'].replace('|', '/')} · {case['canonicalChartId']}]({case['chartUrl']}) | {case['pb'] if case['pb'] is not None else '未知'} | {target if target is not None else '—'} | {distribution} | {position('currentPosition')} / {position('targetPosition')} | {ranks} |")
    lines += ['', '“未展示”可能是排序后超出20首，也可能是已有技术否决；完整原因与全池排名见 JSON。',
              '', '## 各模式参与与截断', '', '| 模式 | M0候选 | 扩展池 | Cohort交集 | M1全池/展示 | M2全池/展示 | M3全池/展示 |',
              '|---|---:|---:|---:|---|---|---|']
    for mode, row in coverage['modes'].items():
        counts = [f"{row['models'][m]['participating']} / {row['models'][m]['selected']}" for m in ('M1', 'M2', 'M3')]
        lines.append(f"| {mode} | {row['baselineCount']} | {row['poolCount']} | {row['cohortIntersection']} | "+' | '.join(counts)+' |')
    lines += ['', '## 限制', ''] + ['- '+value for value in report['limitations']]
    return '\n'.join(lines)+'\n'


def main():
    parser = argparse.ArgumentParser()
    for name in ('center', 'artifact', 'authority', 'r14-report', 'r13-report', 'r13-bundle',
                 'r12-bundle', 'original', 'feedback', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--player-id', required=True)
    args = parser.parse_args(); root = Path(__file__).resolve().parents[2]
    center, out = args.center.resolve(), args.output.resolve()
    if out.is_relative_to(root) or out.is_relative_to(center):
        raise ValueError('Private output outside source/business trees required')
    out.mkdir(parents=True, exist_ok=True, mode=0o700); out.chmod(0o700); bootstrap(center, out)
    authorized = (center/'userdata'/args.player_id, center/'userdata/.taiko-publications'/args.player_id)
    def guard(event, values):
        if event in ('sqlite3.connect', 'socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
            raise PermissionError('No DB/network/process')
        if event == 'open' and isinstance(values[0], (str, bytes)):
            path = Path(os.fsdecode(values[0])).resolve(); mode, flags = values[1:3]
            if path.is_relative_to(center/'userdata') and not any(path.is_relative_to(p) for p in authorized):
                raise PermissionError('Other player forbidden')
            if path.is_relative_to(center) and ((isinstance(mode, str) and any(c in mode for c in 'wax+')) or flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)):
                raise PermissionError('Business writes forbidden')
    sys.addaudithook(guard)
    from taiko_store.publication import PublicationStore
    from sakura_taiko_core.rating.v1 import aggregate_topN_value
    from taiko_bot.recommendation_pilot.cohort import catalog_revision
    from taiko_bot.recommendation_pilot.review_adapter_r12 import digest, parse_owner_review
    from taiko_bot.recommendation_pilot.agent_intake_r15 import load_agent_package_r15
    from taiko_bot.recommendation_pilot.cohort_query_r15 import logical_mapping, rating_query, evaluate_native
    from taiko_bot.recommendation_pilot.cohort_models_r15 import run_models_r15
    from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
    from taiko_bot.recommendation_pilot.candidate_pool_r15 import build_pools
    from taiko_bot.recommendation_pilot.cohort_bot_r15 import SCHEMA, parse_cohort_request, prepare_cohort, render_cohort
    from taiko_bot.recommendation_pilot.training_match_r13 import evaluate_training_match
    from taiko_bot.recommendation_pilot.reverse_target_r14 import reverse_target
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, target_recommend as targets
    prior = json.loads(args.r14_report.read_text()); r13 = json.loads(args.r13_report.read_text())
    r13bundle = json.loads(args.r13_bundle.read_text()); r12bundle = json.loads(args.r12_bundle.read_text())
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
        raise ValueError('Exact25 original cases required')
    current, meta = capture(PublicationStore(center/'userdata', args.player_id))
    if meta['scoreSha256'] != original['player']['scoreSha256'] or digest(current) != r12bundle['currentFingerprint']:
        raise ValueError('Frozen authorized input changed')
    paths = {n:center/'songs'/n for n in ('song_data.json', 'rating_structured_with_ids.json', 'taiko_goku_onis.json')}
    if (center/'songs/song_data_raw.json').exists(): paths['song_data_raw.json'] = center/'songs/song_data_raw.json'
    revision = catalog_revision(paths)
    if revision != r12bundle['catalogRevision'] or revision != r13bundle['catalogRevision']:
        raise ValueError('Frozen catalog changed')
    # Authority is the exact source used by R1.4; no re-reading TJA is necessary.
    authority_hash = prior['mapping']['provenance']['inputHashes'].get(str(args.authority))
    if authority_hash != sha256(args.authority.read_bytes()).hexdigest():
        raise ValueError('Authority differs from original mapping')
    intake = load_agent_package_r15(args.artifact.read_bytes()); snapshot = intake.snapshot
    mapping = logical_mapping(snapshot, authority, r14_mapping=prior['mapping'])
    rating_results = calc.compute_all_from_userdata_records(current['songs'], targets.RATING_PATH, collapse_duplicate_versions=False)
    rating = rating_query(aggregate_topN_value(rating_results, 'AI_rating', 20), snapshot)
    now = datetime.now(timezone.utc)
    query_cache = {}
    def query(row, target=None):
        key = f"{row['song_id']}:{row['level']}"
        if key not in mapping['charts']:
            return dict(status='unavailable', distribution=None, reasonCodes=['chart_not_exported'])
        cache_key = key, row.get('score'), target
        if cache_key not in query_cache:
            query_cache[cache_key] = evaluate_native(snapshot, mapping['charts'][key], rating, pb=row.get('score'),
                target_score=target, semantics=intake.semantics, as_of=now)
        return deepcopy(query_cache[cache_key])
    pools = build_pools(current, prior['runs'], calculator=calc, targets=targets)
    chart_queries = {key:evaluate_native(snapshot, entry, rating, semantics=intake.semantics, as_of=now)
                     for key, entry in mapping['charts'].items()}
    valid = {canonical(dict(song_id=int(k.split(':')[0]), level=int(k.split(':')[1])))
             for k, value in chart_queries.items() if value['status']=='available'}
    modes = {}; runs = {}; same_pool = {}; mode_coverage = {}
    for mode, previous in prior['runs'].items():
        baseline = previous['models']['M0']; technical = {}
        # Reuse existing bounded extraction and registered training evaluator.
        for context in r13bundle['candidateContexts'].get(mode, {}).values():
            chart = context['scope']['canonicalChartId']
            training = evaluate_training_match(context, target_dimension=mode[4:] if mode.startswith('six:') else None,
                player_evidence=r13bundle['playerEvidence'].get(mode, {}), as_of=now)
            training['sixDimensionMatch'] = context.get('sixDimensionMatch')
            technical[chart] = training
        for case in r13['cases']:
            if case['mode'] == mode: technical[case['canonicalChartId']] = case['r13Training']
        # Original rows remain authoritative when the same chart is recalled.
        rows_by_chart = {canonical(r):r for r in pools[mode]}
        rows_by_chart.update({canonical(r):r for r in baseline})
        refs = {key:query(row, row.get('target_score')) for key, row in rows_by_chart.items()}
        entry = dict(baselineHash=digest(baseline), r13Rows=previous['models']['R13'],
            r14Models=previous['models'], candidatePool=pools[mode], evidenceByChart=refs, technicalByChart=technical)
        modes[mode] = entry
        kwargs = dict(r13_rows=entry['r13Rows'], evidence_by_chart=refs, technical_by_chart=technical, as_of=now)
        runs[mode] = run_models_r15(baseline, candidate_pool=pools[mode], **kwargs)
        same_pool[mode] = run_models_r15(baseline, **kwargs)
        if runs[mode]['models']['M0'] != baseline or runs[mode]['models']['R13'] != entry['r13Rows']:
            raise ValueError('Frozen baseline drift')
        # A smaller limit affects selection, not candidate facts; regenerate the
        # exact old entry to establish identical current input and Core behavior.
        if mode.startswith('six:'):
            regenerated = deepcopy(calc.compute_recommendations_from_records(current['songs'], best_key=mode[4:], limit=20, json_path=targets.RATING_PATH))
            old_pb = {canonical(r):r.get('score') for r in pools[mode]+baseline}
            for row in regenerated: row['score'] = old_pb.get(canonical(row))
        else:
            regenerated = deepcopy(targets.compute_target_recommendations_from_userdata(current, mode).rows)
            for row in regenerated: row['target_key'] = mode
        if regenerated != baseline: raise ValueError('Regenerated M0 differs from R1.4')
        mode_coverage[mode] = dict(baselineCount=len(baseline), poolCount=len(pools[mode]),
            cohortIntersection=len(set(rows_by_chart)&valid), models={m:dict(
                participating=len(runs[mode]['audit'][m]['participatingCharts']),
                selected=len(runs[mode]['audit'][m]['selectedParticipatingCharts'])) for m in ('M1','M2','M3')})
    bundle = dict(schema=SCHEMA, currentFingerprint=digest(current), catalogRevision=revision,
                  generatedAt=now.isoformat(), modes=modes)
    write_private(out/'cohort-bundle.json', bundle)
    labels = {'stamina':'体力','speed':'高速处理','rhythm':'节奏处理','complex':'复合处理','accuracy_power':'精度力','daigouryoku':'大歌力'}
    previews = []
    for mode, run in runs.items():
        tail = ('综合' if mode=='six:rating' else '专项 '+labels[mode[4:]] if mode.startswith('six:') else
                {'goku':'冲分 极','jinya':'冲分 金雅','full_combo':'皇冠 FC','dondaful':'皇冠 DF'}[mode])
        for model in ('M1','M2','M3'):
            request = parse_cohort_request('试点 R1.5 '+model+' '+tail)
            actual, status, refs = prepare_cohort(run['models']['M0'], current=current, catalog_revision=revision,
                request=request, bundle_path=out/'cohort-bundle.json', as_of=now)
            if status!='R15_BOUND' or any(actual['models'][m]!=run['models'][m] for m in ('M0','M1','M2','M3','R13')):
                raise ValueError('Bot bridge output differs from evaluation: '+mode+' '+model+' '+status)
            previews.append(render_cohort(actual, request, status=status, references=refs))
    cases = []
    for old in prior['cases']:
        case = deepcopy(old); mode = case['mode']; chart = case['canonicalChartId']
        row = next(r for r in runs[mode]['models']['M0'] if canonical(r)==chart)
        case['cohortR15'] = query(row, row.get('target_score'))
        case['r15Ranks'] = {m:next((i for i,r in enumerate(rows,1) if canonical(r)==chart),None)
                            for m,rows in runs[mode]['models'].items()}
        case['r15FullPoolRanks'] = {m:next((i for i,r in enumerate(rows,1) if canonical(r)==chart),None)
                                    for m,rows in runs[mode]['evaluatedModels'].items()}
        case['reverseTargetR15'] = reverse_target(row.get('target_score'), [case['cohortR15']], canonical_chart_id=chart)
        if old['ranks']['R13'] is None and case['r15FullPoolRanks']['M3'] is not None:
            raise ValueError('R1.3 veto resurrected')
        cases.append(case)
    def union_count(name, field, group=runs):
        return len({chart for run in group.values() for chart in run['audit'][name][field]})
    baseline_charts = {canonical(r) for run in runs.values() for r in run['models']['M0']}
    pool_charts = {canonical(r) for rows in pools.values() for r in rows} | baseline_charts
    r14_valid = {q['distribution']['canonicalChartId'] for q in prior['chartQueries'].values() if q['status']=='available'}
    coverage = dict(inputCharts=intake.report['inputChartCount'], logicalIdentityMapped=mapping['coverage']['logicalIdentityMapped'],
        validDistributions=len(valid), quarantinedCharts=intake.report['inputChartCount']-len(valid),
        eligiblePoolIntersection=len(pool_charts&valid), frozenM0Intersection=len(baseline_charts&valid),
        r14VerifiedIntersection=len(baseline_charts&r14_valid), exactOwnerCases=len(cases),
        models={m:dict(**{f:union_count(m,f) for f in ('participatingCharts','selectedParticipatingCharts',
                    'targetAssessmentCharts','selectedTargetAssessmentCharts','evidenceConsultedCharts')},
                    rankChanged=sum(run['audit'][m]['rankChanged'] for run in runs.values()), targetsChanged=0,
                    priorityCount=sum(len(run['audit'][m]['priority']) for run in runs.values())) for m in ('M1','M2','M3')},
        samePoolModels={m:dict(participatingCharts=union_count(m,'participatingCharts',same_pool),
            targetAssessmentCharts=union_count(m,'targetAssessmentCharts',same_pool)) for m in ('M1','M2','M3')},
        modes=mode_coverage, r14=prior['coverage'],
        meaning='Distinct chart counts across modes; rank changes are mode-row positions, not effectiveness')
    limitations = ['当前Bot定数和正式Core计算个人Rating；Agent历史中心只作现有近邻参考，不声称是按当前Bot重算的群体。',
        '双方Revision仅保留追溯，不再要求内容等价。逻辑ID相同不能证明音符时间轴或旧计分配置完全相同。',
        'CI、匹配总体覆盖率、时区和皇冠统计未导出，保持未知；源截止时间不用于判断绝对数据年龄。',
        'PB相对群体偏低不意味着能力不足；目标高于Q75也不意味着个人不可达。',
        '完整池先评价后展示20首；新普通候选参考不冒充已验证训练替代，专用B4门槛和R1.3技术否决保留。',
        '仅一个Rating中心，反向Rating估计unavailable；不影响正向参考。未生成任何新数值目标。',
        '25条Owner反馈属于开发集，原评价未覆盖；排序变化不证明泛化、实际接受率或训练收益。']
    report = dict(schema='bot-r1.5-private-comparison/1', generatedAt=now.isoformat(), coverage=coverage,
        ratingQuery=rating, mapping=mapping, intake=intake.report, chartQueries=chart_queries,
        runs=runs, samePoolRuns=same_pool, cases=cases, limitations=limitations,
        previousModels={mode:run['models'] for mode,run in prior['runs'].items()},
        source=dict(parentSha='106677987b845a9173e8721d8cf8f978eaf700bf', player=meta,
            feedbackSha256=sha256(raw.encode()).hexdigest(), r14ReportSha256=sha256(args.r14_report.read_bytes()).hexdigest(),
            currentRatingConfigSha256=sha256(targets.RATING_PATH.read_bytes()).hexdigest(),
            generatorSha256=sha256(Path(__file__).read_bytes()).hexdigest()))
    if catalog_revision(paths)!=revision: raise ValueError('Catalog changed during replay')
    write_private(out/'comparison.json', report); write_private(out/'coverage.json', coverage)
    write_private(out/'owner-review-comparison.md', render(report)); write_private(out/'bot-preview.txt','\n\n'.join(previews))
    print(json.dumps(coverage, ensure_ascii=False))


if __name__=='__main__': main()
