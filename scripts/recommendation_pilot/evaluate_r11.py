"""Thirty reproducible, synthetic R1.1 comparisons; no real-player labels.

Run only through run_qa.py's isolated loader. Candidate generation is unchanged
Core. Targets and evidence are explicitly synthetic scenario inputs shared by all
four models, not Core predictions or newly collected human judgments.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from sakura_taiko_core.recommendation import candidates
from sakura_taiko_core.rating.v1 import aggregate_topN_value
from taiko_bot.recommendation_pilot.cohort import parse_artifact, RATING_DEFINITION, SCORE_DEFINITION
from taiko_bot.recommendation_pilot.optimization import Binding, run_optimization
from taiko_bot.recommendation_pilot.actionability import target_hash, compose_priority
from taiko_bot.recommendation_pilot.six_dimension import build_reference, chart_feature, match
from fixtures import aggregate, catalog, records

BASE_SHA = '67f0e5af6a6c2b4c4ca450f5e0121d9541e1465c'
AS_OF = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
CATALOG = 'synthetic-r11-catalog-v1'
MODELS = ('M0', 'M1', 'M2', 'M3')
REGIMES = ('supported-score', 'high-target', 'low-target', 'lopsided-speed',
           'family-diversity', 'small-cohort', 'revision-mismatch',
           'stale-prediction', 'crown-attempt-evidence', 'specialty-no-evaluator')
REVIEW_FOCUS = {
    'supported-score': '比较原目标、Daily/Progress/Stretch 的明确性及准备程度；估计值是合成输入。',
    'high-target': '原目标高于个人合成 PB 估计，检查降低后的具体动作及其证据是否合理。',
    'low-target': '原目标仅高于 PB 100 分且玩家 PB 超过 Cohort Q75；检查是否仍然过低。',
    'lopsided-speed': '检查速度需求偏科和未玩谱面的匹配解释；没有个人 HS 偏好证据。',
    'family-diversity': '检查同家族谱面是否挤占优先尝试列表，以及质量与多样性的平衡。',
    'small-cohort': '有效样本量不足，检查精确保留 M0，不展示假可靠群体证据。',
    'revision-mismatch': 'Snapshot Revision 不一致，检查精确保留 M0。',
    'stale-prediction': '个人估计证据过期，检查不能靠降低目标恢复推荐资格。',
    'crown-attempt-evidence': '对比有近期独立演奏判定与缺少演奏证据的 FC 候选，不用分数校准替代皇冠证据。',
    'specialty-no-evaluator': '专项、Discovery、Challenge 缺少各自证据时不能用六维或 Cohort 代替。',
}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def identity(row):
    return f"synthetic:{row['song_id']}:{row['level']}"


def _context(row, index, regime):
    canonical = identity(row)
    action = dict(profile='synthetic-only', region='CN', canonicalChartId=canonical,
                  catalogRevision=CATALOG, chartRevision=f'chart-{canonical}-v1',
                  sourceHash='synthetic-source-v1', scoreRevision='synthetic-scores-v1',
                  portfolioRevision='synthetic-portfolio-v1', intent='score_improvement',
                  subtype='score_target', target_score=row['target_score'], horizon='near_term')
    scope = {k: action[k] for k in ('profile', 'region', 'canonicalChartId', 'catalogRevision',
                                    'sourceHash', 'scoreRevision', 'portfolioRevision')}
    pb = row['score']
    stable = (pb or 810000) + (15000 if index % 2 else 25000)
    evidence = dict(scope=scope, evidenceRefs=['synthetic:scenario-definition'],
                    knownAt='2026-11-28T23:00:00+00:00', availability='active',
                    identityVerified=True, targetSupported=True,
                    rating=dict(sampleCount=40, modelVersion='core-v1', scoreRevision=action['scoreRevision']),
                    prediction=dict(modelVersion='core-estimator/1',
                        sufficiencyRuleRef='core-estimator/pool-distance-extrapolation/1',
                        stableNeighborCount=12, pbNeighborCount=12, poolKind='same_difficulty',
                        poolCount=40, targetIdentityExcluded=True, dataSufficiency='ok',
                        featureCutoff='2026-11-28T22:00:00+00:00',
                        generatedAt='2026-11-28T23:00:00+00:00',
                        knownAt='2026-11-28T23:00:00+00:00',
                        scoreRevision=action['scoreRevision'], canonicalChartId=canonical),
                    estimate=dict(currentBestScore=pb, stableScore=stable,
                                  pbScore=stable + 25000, scoreUpperBound=1200000, reliability=.9))
    if regime == 'stale-prediction':
        evidence['prediction']['generatedAt'] = '2026-08-01T00:00:00+00:00'
        evidence['prediction']['featureCutoff'] = '2026-07-31T00:00:00+00:00'
    if regime == 'crown-attempt-evidence':
        action.update(intent='crown_completion', subtype='full_combo', target_score=None,
                      target=dict(kind='crown', crown='full_combo'))
        if index % 2 == 0:
            evidence.update(recordSemantics='verified_attempt',
                crown=dict(current=dict(full_combo=False, dondaful_combo=False),
                           platform='synthetic-CN', mode='normal'),
                attemptWindow=dict(complete=True, **{'from': '2026-10-30T00:00:00+00:00', 'to': AS_OF.isoformat()}),
                attempts=[dict(attemptId=f'synthetic-{canonical}-{day}', comboAttemptId=f'synthetic-{canonical}-{day}',
                               occurredAt=f'2026-11-{day}T12:00:00+00:00', knownAt=f'2026-11-{day}T12:00:00+00:00',
                               scope=deepcopy(scope), platform='synthetic-CN', mode='normal',
                               good=979, ok=20, ng=1, total=1000, combo=998)
                          for day in (26, 27, 28)])
    if regime == 'specialty-no-evaluator':
        intent, subtype, target = (
            ('dimension_training', 'dimension_practice', dict(dimension='speed')),
            ('discovery', 'level_matched_discovery', dict(kind='explore_chart')),
            ('challenge', 'dan_task', dict(kind='challenge_task')))[index % 3]
        action.update(intent=intent, subtype=subtype, target=target, target_score=None)
    action['targetHash'] = target_hash(action)
    return dict(action=action, evidence=evidence,
                familyId=f'synthetic-family-{index // 2}' if regime == 'family-diversity' else canonical)


def synthetic_cases():
    """Three distinct achieved-Rating regimes crossed with ten failure/success cases."""
    for level_index, rating_level in enumerate(('low', 'mid', 'high')):
        for regime_index, regime in enumerate(REGIMES):
            cfg = deepcopy(catalog())
            # Broader synthetic histories retain the existing fixture schema. This
            # creates played/unplayed candidates without changing Core selection.
            source_records = records(level_index)
            inputs = [dict(source_records[(i - 1) % len(source_records)], song_no=i,
                           level=4 if i % 5 else 5,
                           good_cnt=(760, 850, 950)[level_index] + i % 30,
                           ok_cnt=(100, 80, 20)[level_index], ng_cnt=(140, 70, 30)[level_index] - i % 30,
                           high_score=(700000, 800000, 900000)[level_index] + i * 700)
                      for i in range(1, 43)]
            if regime == 'lopsided-speed':
                for key, song in cfg['songs'].items():
                    song['瞬间密度'] = 25 if int(key) <= 42 else 95
            stats, songs, table = candidates.build_all_stats_from_records(inputs, cfg, default_ids={})
            basis = ('rating', 'stamina', 'speed')[regime_index % 3]
            raw_rows = candidates.recommend_songs(stats, songs, table, basis, 6,
                default_ids={}, cn_available_chart_keys={(x['id'], x['level']) for x in songs.values()})
            scores = {(r['song_no'], r['level']): r['high_score'] for r in inputs}
            rows = []
            for index, raw in enumerate(raw_rows):
                pb = scores.get((raw['song_id'], raw['level']))
                gap = (70000 if regime == 'high-target' else 100 if regime == 'low-target'
                       else (10000 if index % 2 else 30000))
                row = dict(raw, score=pb, target_key='synthetic-score',
                           target_score=(pb + gap) if pb is not None else None)
                if regime == 'crown-attempt-evidence':
                    row.update(target_key='fc', target_score=None)
                elif regime == 'specialty-no-evaluator':
                    row.update(target_key=('speed', 'discovery', 'challenge')[index % 3], target_score=None)
                rows.append(row)
            reference = build_reference(stats, basis=basis, default_ids={})
            features = {(s['id'], s['level']): chart_feature(s) for s in songs.values()}
            rating = aggregate_topN_value(stats, 'AI_rating', 20)
            data = aggregate()
            data['catalogRevision'] = CATALOG
            template = data['rows'][0]
            data['identities'] = [dict(songId=r['song_id'], level=r['level'], canonicalChartId=identity(r)) for r in rows]
            data['rows'] = [dict(template, canonicalChartId=identity(r),
                                ratingPosition=dict(low=rating - .5, high=rating + .5),
                                scoreQ25=(r['score'] or 800000) + 10000,
                                scoreQ50=(r['score'] or 800000) + 20000,
                                scoreQ75=(r['score'] or 800000) + 35000,
                                medianCI=[(r['score'] or 800000) + 19000, (r['score'] or 800000) + 21000])
                            for r in rows]
            if regime == 'small-cohort':
                for item in data['rows']:
                    item['effectiveSampleSize'] = 5
            if regime == 'low-target':
                for item, row in zip(data['rows'], rows):
                    pb = row['score'] or 800000
                    item.update(scoreQ25=pb - 35000, scoreQ50=pb - 25000,
                                scoreQ75=pb - 15000, medianCI=[pb - 26000, pb - 24000])
            bindings = {identity(r): Binding(identity(r), CATALOG, 'synthetic-r1',
                f'chart-{identity(r)}-v1', 'synthetic-source-v1', RATING_DEFINITION,
                SCORE_DEFINITION, 'synthetic:explicit-binding') for r in rows}
            if regime == 'revision-mismatch':
                bindings = {key: Binding(**dict(asdict(value), snapshot_revision='wrong-snapshot'))
                            for key, value in bindings.items()}
            contexts = {identity(r): _context(r, i, regime) for i, r in enumerate(rows)}
            outputs = run_optimization(rows, artifact=parse_artifact(data), rating_position=rating,
                catalog_revision=CATALOG, reference=reference, features=features, table=table,
                bindings=bindings, contexts=contexts, as_of=AS_OF)
            decision_input = dict(catalog=cfg, playerRecords=inputs, originalRows=rows,
                cohort=data, bindings={k: asdict(v) for k, v in bindings.items()},
                contexts=contexts, reference=asdict(reference) if reference else None,
                ratingPosition=rating, basis=basis, asOf=AS_OF.isoformat())
            yield dict(caseId=f'r11-{rating_level}-{regime}', scenario=regime,
                       reviewFocus=REVIEW_FOCUS[regime],
                       ratingLevel=rating_level, achievedRating=rating, input=decision_input,
                       sixDimensionDiagnostics={identity(r): match(reference, features.get((r['song_id'], r['level'])), table)
                                                for r in rows},
                       inputSha256=digest(decision_input), outputs=outputs,
                       outputSha256={m: digest(out) for m, out in outputs.items()})


def _distribution(values):
    values = sorted(values)
    if not values:
        return dict(count=0, min=None, q25=None, median=None, q75=None, max=None)
    def quantile(p):
        position = (len(values) - 1) * p
        lower = int(position)
        return values[lower] + (values[min(lower + 1, len(values) - 1)] - values[lower]) * (position - lower)
    return dict(count=len(values), min=values[0], q25=quantile(.25), median=median(values),
                q75=quantile(.75), max=values[-1])


def priority_pages(rows):
    """Match actual Bot exposure: recompute the gate on each five-row page."""
    return [compose_priority(rows[offset:offset + 5], limit=5)
            for offset in range(0, len(rows), 5)]


def priority_exposure(rows):
    return [dict(page=index + 1, canonicalChartIds=[identity(r) for r in page],
                 priorityCount=len(page), readyCount=sum(r['actionability']['readiness'] == 'ready_now' for r in page))
            for index, page in enumerate(priority_pages(rows))]


def measure(rows, baseline, contexts):
    ids, base_ids = [identity(r) for r in rows], [identity(r) for r in baseline]
    types, eligible = Counter(r['target_key'] for r in rows), set(r['target_key'] for r in baseline)
    targets, suggested, daily, progress, stretch, high, low = [], [], [], [], [], [], []
    for row in rows:
        pb, target = row.get('score'), row.get('target_score')
        estimate = contexts.get(identity(row), {}).get('evidence', {}).get('estimate', {})
        if pb is not None and target is not None:
            targets.append(target - pb)
            target = row.get('suggestedTargetScore', target)
            suggested.append(target - pb)
            # Diagnostic scenario bounds, not independent future-play outcomes.
            upper = estimate.get('pbScore')
            if upper is not None:
                high.append(target > upper)
                low.append(0 < target - pb <= max(1000, .05 * max(upper - pb, 0)))
        step = row.get('targetTiers', {}).get('daily')
        if pb is not None and step is not None:
            daily.append(step - pb)
        for name, values in (('progress', progress), ('stretch', stretch)):
            step = row.get('targetTiers', {}).get(name)
            if pb is not None and step is not None:
                values.append(step - pb)
    ratio = lambda values: sum(values) / len(values) if values else None
    priority = [row for page in priority_pages(rows) for row in page]
    ready = sum(r['actionability']['readiness'] == 'ready_now' for r in priority)
    families = [contexts.get(identity(r), {}).get('familyId', identity(r)) for r in rows]
    return dict(candidateCount=len(rows), candidateCoverage=len(set(ids) & set(base_ids)) / len(set(base_ids)) if base_ids else 0,
        typeCounts=dict(types), typeCoverage=len(set(types) & eligible) / len(eligible) if eligible else 0,
        changedRankCount=sum(left != right for left, right in zip(ids, base_ids)),
        duplicateRate=1 - len(set(ids)) / len(ids) if ids else 0,
        familyDuplicateRate=1 - len(set(families)) / len(families) if families else 0,
        difficultyCounts=dict(Counter(str(r['level']) for r in rows)),
        effectiveCohortCoverage=sum('cohort' in r for r in rows) / len(rows) if rows else 0,
        formalTargetGap=_distribution(targets), suggestedTargetGap=_distribution(suggested), dailyTargetGap=_distribution(daily),
        progressTargetGap=_distribution(progress), stretchTargetGap=_distribution(stretch),
        priorityCount=len(priority), priorityReadyCount=ready,
        priorityTypeCounts=dict(Counter(r['action']['intent'] for r in priority)),
        priorityReadyRatio=ready / len(priority) if priority else None,
        priorityPages=priority_exposure(rows),
        syntheticBoundHighTargetRatio=ratio(high), syntheticSmallGapLowTargetRatio=ratio(low),
        humanHighTargetRatio=None, humanLowTargetRatio=None, humanPlausibility=None,
        MAE=None, medianAE=None, precisionAtK=None, ndcgAtK=None, actualAcceptanceRate=None)


def build_report():
    cases = list(synthetic_cases())
    comparison = []
    for case in cases:
        baseline = case['input']['originalRows']
        comparison.append(dict(caseId=case['caseId'], scenario=case['scenario'],
            ratingLevel=case['ratingLevel'], achievedRating=case['achievedRating'],
            inputSha256=case['inputSha256'], outputSha256=case['outputSha256'],
            m0Unchanged=case['outputs']['M0'] == baseline,
            models={m: measure(rows, baseline, case['input']['contexts']) for m, rows in case['outputs'].items()}))
    common = dict(experimentVersion='bot-r1.1', baseSha=BASE_SHA, syntheticOnly=True,
        caseCount=len(cases), asOf=AS_OF.isoformat(), realAgentArtifactUsed=False,
        realOwnerReviewsReused=0, previouslyReviewedCasesNotResubmitted=185,
        historicalComplaintPriorities={'show-target': 21, 'explain-action': 20, 'high-speed-context': 4},
        priorReviewReuseReason='No exact original input/output snapshots; complaint categories select cases only.',
        coverageDenominator='same unchanged Core candidate pool per case, not full catalog',
        priorityExposure='A is recomposed independently for each actual five-row Bot page; counts sum page exposures.',
        targetSemantics='Scenario-defined formal target is preserved. Suggested Daily is a separately evaluated concrete action; milestones are not predictions.',
        proxySemantics='High: target > synthetic personal PB estimate. Low: positive gap <= max(1000, 5% of estimated PB headroom). Neither is a human judgment.',
        effectiveness='unproven; no heldout outcomes or new Owner judgments',
        productionDefault='M0 unchanged', limitations=[
            'No real cohort identity/statistical contract has been verified.',
            'Synthetic evidence exercises contracts; it does not validate estimator accuracy.',
            'Crown without attempts, missing specialty evaluators and unplayed score targets must fall back.',
            'High/low proxies are synthetic bounds, not successful-play probabilities.',
            'High-speed scenario is a pattern-demand stress test, not a verified personal HS preference.',
            'Formal targets remain fixed; optional calibrated steps require separate future evaluation.'])
    model_totals = {}
    for model in MODELS:
        measured = [c['models'][model] for c in comparison]
        count = sum(m['candidateCount'] for m in measured)
        score_count = sum(m['formalTargetGap']['count'] for m in measured)
        visible_count = sum(m['priorityCount'] for m in measured)
        gaps = [r.get('suggestedTargetScore', r['target_score']) - r['score']
                for case in cases for r in case['outputs'][model]
                if r.get('score') is not None and r.get('target_score') is not None]
        model_totals[model] = dict(candidateCount=count,
            changedRankCount=sum(m['changedRankCount'] for m in measured),
            changedRankCaseCount=sum(m['changedRankCount'] > 0 for m in measured),
            effectiveCohortCoverage=sum(m['effectiveCohortCoverage'] * m['candidateCount'] for m in measured) / count if count else 0,
            candidateCoverage=1 if count else 0,
            typeCounts=dict(sum((Counter(m['typeCounts']) for m in measured), Counter())),
            priorityTypeCounts=dict(sum((Counter(m['priorityTypeCounts']) for m in measured), Counter())),
            duplicateCount=sum(round(m['duplicateRate'] * m['candidateCount']) for m in measured),
            suggestedTargetGap=_distribution(gaps), priorityCount=visible_count,
            priorityReadyCount=sum(m['priorityReadyCount'] for m in measured),
            nonemptyPriorityCaseCount=sum(m['priorityCount'] > 0 for m in measured),
            syntheticBoundHighTargetRatio=sum((m['syntheticBoundHighTargetRatio'] or 0) * m['formalTargetGap']['count'] for m in measured) / score_count if score_count else None,
            syntheticSmallGapLowTargetRatio=sum((m['syntheticSmallGapLowTargetRatio'] or 0) * m['formalTargetGap']['count'] for m in measured) / score_count if score_count else None,
            humanPlausibility=None, actualAcceptanceRate=None)
    report = dict(common, aggregate=model_totals, comparisons=comparison)
    review_cases = []
    for case in cases:
        exposure = {model: priority_exposure(rows) for model, rows in case['outputs'].items()}
        exposure_hash = digest(exposure)
        review_cases.append(dict(case, priorityExposure=exposure, exposureSha256=exposure_hash,
            review=dict(status='pending', judgments={m: None for m in MODELS},
                        preferredModel=None, issueCategories=[], correction=None, notes=None),
            exactReviewKey=digest(dict(inputSha256=case['inputSha256'], outputSha256=case['outputSha256'],
                                      exposureSha256=exposure_hash))))
    queue = dict(common, status='pending-owner-review', cases=review_cases)
    return dict(comparison=report, ownerReview=queue)


def write_reports(destination):
    result = build_report()
    report, queue = result['comparison'], result['ownerReview']
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for name, value in (('comparison.json', report), ('owner-review.json', queue)):
        (destination / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    (destination / 'owner-review.md').write_text(render_review(queue))
    return report


def render_review(queue):
    """Readable case-level review; JSON retains all exact evidence and outputs."""
    lines = ['# BOT-R1.1 新增合成 Owner Review', '',
             '30 个新增合成比较案例，均待人工评价；不重提原185条已评价记录。每个案例只需给出整体偏好与问题说明。', '',
             '各模型使用相同 Core 候选。目标和估计证据是合成情景输入，不表示真实预测效果。M0 维持默认。', '',
             '模型格：排序 · 建议分数（或类型） · 动作评价 · 是否进入 A。每5条为 Bot 实际一页，逐页独立重算 A 门槛；空组允许。', '',
             'M0 为原结果，没有新增动作评价。Ready-Now 不保证成功。完整输入、分位数、证据和各模型输出见 owner-review.json。', '']
    labels = {'ready_now': 'Ready', 'reasonable_stretch': 'Stretch', 'not_actionable': '不可行动'}
    for index, case in enumerate(queue['cases'], 1):
        lines.extend([f"## {index}. {case['caseId']}", '', case['reviewFocus'], '',
                      f"合成 Rating：{case['achievedRating']:.4f}；六维参考：{case['input']['basis']}。", '',
                      f"精确评价关联键：`{case['exactReviewKey']}`", '',
                      '| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |',
                      '|---|---:|---:|---|---|---|---|'])
        maps = {model: {identity(r): (rank, r) for rank, r in enumerate(case['outputs'][model], 1)} for model in MODELS}
        priority = {model: {identity(r) for page in priority_pages(case['outputs'][model]) for r in page} for model in MODELS}
        for row in case['outputs']['M0']:
            canonical = identity(row)
            cells = []
            for model in MODELS:
                rank, result = maps[model][canonical]
                score = result.get('suggestedTargetScore', result.get('target_score'))
                readiness = labels.get(result.get('actionability', {}).get('readiness'), 'M0回退' if model != 'M0' else '原结果')
                cells.append(f"#{rank} · {score if score is not None else result['target_key']} · {readiness}" + (' · A' if canonical in priority[model] else ''))
            lines.append(f"| {row.get('title', canonical)} / {row['level']} | {row['score'] if row['score'] is not None else '未玩'} | {row['target_score'] if row['target_score'] is not None else row['target_key']} | " + ' | '.join(cells) + ' |')
        lines.extend(['', '评价状态：**pending**', '',
                      '整体偏好（M0/M1/M2/M3/都不合理）：____', '',
                      '问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____', ''])
    return '\n'.join(lines).rstrip() + '\n'
