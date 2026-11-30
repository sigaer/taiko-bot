"""Render private R1.7 acceptance artifacts from an already computed report.

No data loading, prediction, group reassignment or file writing occurs here.
Group names follow the existing B4 contract. B/C/D need explicit classification
from the caller; absent classification remains unassigned rather than becoming
an invented fallback group. Original Owner cases are historical, never reissued.
"""
from hashlib import sha256
import json

from taiko_bot.recommendation_pilot.actionability import compose_priority
from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical

MODELS = ('M0', 'M1', 'M2', 'M3')
COURSES = {1: '简单', 2: '普通', 3: '困难', 4: '鬼', 5: '里'}
GROUPS = {'A': 'Priority / 优先尝试', 'B': 'Worth Improving / 值得提升',
          'C': 'Long-term Challenge / 长期挑战', 'D': 'Discovery / 自由探索'}
CONTRACT = 'docs/batch4/priority-actionability-contract.md'
QUALITY_REASONS = {
    'EXISTING_NORMALIZED_MATCH_OVER_DEMAND': '已有六维归一化匹配显示谱面需求超出当前匹配范围',
    'LARGE_PERSONAL_GAP_WITH_GROUP_CONTEXT': 'PB 与目标分差较大，结合群体参考需谨慎排序',
    'CROSSES_SOURCE_IQR_NOT_PERSONAL_IMPOSSIBILITY': 'PB 到目标跨越群体中间区间；不据此判定个人不可达',
    'ORIGINAL_TARGET_NOT_SUPPORTED_BY_PERSONAL_EVIDENCE': '独立个人证据暂不支持原目标',
    'SEPARATE_B4_DAILY_ACTION_AVAILABLE': '另有通过既有专用门槛的日常练习动作',
    'ORIGINAL_STEP_SMALL_RELATIVE_TO_PERSONAL_STABLE': '原目标增量相对个人稳定分估计较小',
    'R13_DEPRIORITIZATION_RETAINED': '保留 R1.3 已有的降优先级决定',
}
POSITION_LABELS = {'below_q25': '低于Q25', 'within_iqr': 'Q25–Q75', 'above_q75': '高于Q75', 'unknown': '未知'}
PERSONAL_LABELS = {'too_high': '个人证据：原目标过高', 'too_low': '个人证据：原目标过低',
                   'reasonable': '个人证据：原目标合理', 'unknown': '个人证据：未知'}


def _map(value):
    return value if isinstance(value, dict) else {}


def _cell(value):
    if value is None or value == '':
        return 'unknown'
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).replace('|', '\\|').replace('\n', '<br>')


def _table(headers, rows):
    return '\n'.join(['| ' + ' | '.join(headers) + ' |',
                      '|' + '|'.join('---' for _ in headers) + '|',
                      *['| ' + ' | '.join(_cell(value) for value in row) + ' |' for row in rows]])


def _historical(report):
    result = set()
    for item in report.get('historicalCases', []):
        chart = item if isinstance(item, str) else _map(item).get('canonicalChartId', _map(item).get('chart'))
        if isinstance(chart, str):
            result.add(chart)
    return result


def _details(report, mode, chart, model=None):
    details = dict(_map(_map(_map(report.get('rowDetails')).get(mode)).get(chart)))
    if model is not None:
        classification = _map(_map(details.get('classificationByModel')).get(model))
        if classification:
            details['classification'] = classification
    return details


def _pb(row, details):
    return row.get('score') if row.get('score') is not None else details.get('currentPB', details.get('pb'))


def _with_side_context(row, details, model):
    """Read-only presentation overlay; M0's actual inputs and rows stay intact."""
    presented = dict(row)
    context = _map(_map(details.get('modelContextByModel')).get(model))
    if context and not presented.get('targetContextR16'):
        presented['targetContextR16'] = _map(context.get('targetContextR16')) or context
    cohort = _map(details.get('cohort'))
    if cohort and not _distribution(presented):
        presented['cohortR16'] = cohort
    return presented


def _rows(run, model, *, full=False):
    if full:
        return _map(run.get('evaluatedModels')).get(model, _map(run.get('models')).get(model, []))
    return _map(run.get('models')).get(model, [])


def _find(run, model, chart):
    selected = _rows(run, model)
    for index, row in enumerate(selected, 1):
        if canonical(row) == chart:
            return row, str(index)
    for index, row in enumerate(_rows(run, model, full=True), 1):
        if canonical(row) == chart:
            return row, f'未入 Top20；全池{"原生成器" if model == "M0" else " "}{index}'
    return None, '无候选动作'


def _priority(run, model, details_by_chart):
    selected = _rows(run, model)
    charts = {canonical(row) for row in selected}
    source = _map(_map(run.get('audit')).get(model)).get('priority', selected)
    # This document displays the entire slate, not a slice of a globally valid A.
    valid = compose_priority([row for row in source if canonical(row) in charts
                              and _map(details_by_chart.get(canonical(row))).get('availability') == 'active'], limit=20)
    return {canonical(row): row for row in valid}


def _availability_note(details):
    if details.get('availability') == 'active':
        return None
    evidence = details.get('availabilityEvidence')
    offered_missing = ('OFFICIAL_DIFFICULTY_NOT_OFFERED' in json.dumps(evidence, ensure_ascii=False)
                       or _map(evidence).get('officialStar') == 0)
    return ('当前国行难度未提供' if offered_missing else '可用性未确认') + '，不建议按该动作尝试'


def _star(row, details):
    star = details.get('star', details.get('stars', row.get('star', row.get('stars'))))
    if type(star) in (int, float) and star > 0:
        return f'★{star}'
    return '目录未提供' if star == 0 else '星级未知'


def _group(row, details, priorities):
    unavailable = _availability_note(details)
    if unavailable:
        return '未分组', 'not_actionable', unavailable
    chart = canonical(row)
    if chart in priorities:
        action = priorities[chart]
        evaluation = _map(action.get('actionability'))
        target = action.get('target_score')
        role = '日常动作' if action.get('actionRole') == 'separate_daily_calibration' else '原动作'
        return 'A', evaluation.get('readiness', 'unknown'), f'{role} {target if target is not None else "专用目标"}'
    classification = _map(details.get('classification'))
    group = classification.get('group')
    if group in ('B', 'C', 'D') and classification.get('reason') and classification.get('contractRef'):
        return group, classification.get('readiness', _map(row.get('actionability')).get('readiness', 'unknown')), classification['reason']
    return '未分组', _map(row.get('actionability')).get('readiness', 'unknown'), '缺少 B/C/D 专用分类证据；不由群体位置补全'


def _title(row, details):
    title = details.get('title') or row.get('title') or canonical(row)
    return f'[{_cell(title)}](https://viewer.sakura-bot.cn/songs/{row["song_id"]}?difficulty={row["level"]})'


def _crown(row, details):
    value = details.get('crown', row.get('crown'))
    if not isinstance(value, dict):
        return value if value is not None else 'unknown'
    if value.get('dondaful_combo') is True or value.get('dondaful') is True:
        return 'DF'
    if value.get('full_combo') is True:
        return 'FC'
    if value.get('clear') is True:
        return 'Clear'
    return '未取得（仅明确 False 字段）' if value and all(flag is False for flag in value.values()) else 'unknown'


def _distribution(row):
    for key in ('cohortR16', 'cohortR15', 'cohortR14'):
        evidence = _map(row.get(key))
        distribution = _map(evidence.get('distribution'))
        if evidence.get('status') == 'available' and distribution:
            return distribution
    return {}


def _context(row):
    return _map(row.get('targetContextR16', row.get('cohortTargetAssessment')))


def _technical(row, details):
    technical = _map(details.get('technical')) or _map(row.get('cohortTechnicalR15')) or _map(
        _map(row.get('adaptive')).get('training'))
    signals = []
    for key in ('skillStimulus', 'technicalRelevance', 'difficultyFit', 'prerequisites'):
        signal = _map(technical.get(key))
        text = f'{key}:{signal.get("status", "unknown")}'
        if signal.get('reasonCodes'):
            text += ' (' + ','.join(map(str, signal['reasonCodes'])) + ')'
        if signal.get('evidenceRefs'):
            text += ' refs=' + ','.join(map(str, signal['evidenceRefs']))
        signals.append(text)
    return '；'.join(signals)


def _compact_structure(value):
    if isinstance(value, dict):
        return {key: (f'{len(item)} 条逐小节记录见完整 JSON' if key == 'bars' and isinstance(item, list)
                      else _compact_structure(item)) for key, item in value.items()}
    if isinstance(value, list):
        items = [_compact_structure(item) for item in value[:12]]
        if len(value) > 12:
            items.append(f'另 {len(value) - 12} 条见完整 JSON')
        return items
    return value


def _structure_lines(details):
    structure = _map(details.get('technicalStructure'))
    features = _map(structure.get('features'))
    if not features:
        return ['### 谱面结构依据', '', '结构数据 unknown；不根据 BPM、星级或六维臆测音型。', '']
    labels = {'color_runs':'DON/KAT 连段与换色', 'grid_runs':'12/16/24 分网格连段',
              'local_density':'局部密度（击打数/秒）', 'high_density_sections':'高密度区段分布',
              'tempo_timeline':'BPM / 时间轴', 'sustained_load':'持续谱面负荷',
              'special_notes':'特殊音符', 'branch_semantics':'分支语义'}
    binding = _map(structure.get('binding'))
    lines = ['### 谱面结构依据', '',
             '直接展示已绑定 R1.3 提取结果；这是谱面记号和时间分布，不推断手法或身体训练收益。',
             '时间以 #START 为零点；逐小节明细及过长序列保留在完整 JSON。', '']
    rows = []
    for key, value in features.items():
        feature = _map(value)
        provenance = {name: feature.get(name, binding.get(name))
                      for name in ('canonicalChartId', 'chartRevision', 'sourceHash')}
        provenance['extractorVersion'] = feature.get('extractorVersion', structure.get('extractorVersion'))
        rows.append([labels.get(key, key), feature.get('status', 'unknown'),
            _compact_structure(feature.get('value')), feature.get('coverage', 'unknown'),
            provenance, feature.get('limitations', structure.get('limitations', []))])
    lines.extend([_table(['特征', '状态', '实际结构值', 'coverage', 'binding / 来源', 'limitations'], rows), ''])
    return lines


def _personal_prediction_lines(details):
    context = _map(details.get('personalPrediction'))
    evidence = _map(context.get('evidence'))
    estimate, prediction = _map(evidence.get('estimate')), _map(evidence.get('prediction'))
    lines = ['### 独立个人预测依据', '']
    if not estimate and not prediction:
        return lines + ['个人预测 unknown；群体分位数不能补足个人预测证据。', '']
    fields = [('当前 PB', estimate.get('currentBestScore')), ('稳定分估计', estimate.get('stableScore')),
              ('PB 分估计', estimate.get('pbScore')), ('计分上限', estimate.get('scoreUpperBound')),
              ('reliability', estimate.get('reliability')),
              ('stableNeighborCount', prediction.get('stableNeighborCount')),
              ('pbNeighborCount', prediction.get('pbNeighborCount')),
              ('poolKind', prediction.get('poolKind')), ('poolCount', prediction.get('poolCount')),
              ('dataSufficiency', prediction.get('dataSufficiency')),
              ('targetIdentityExcluded', prediction.get('targetIdentityExcluded')),
              ('featureCutoff', prediction.get('featureCutoff')), ('generatedAt', prediction.get('generatedAt')),
              ('knownAt', prediction.get('knownAt')), ('modelVersion', prediction.get('modelVersion')),
              ('sufficiencyRuleRef', prediction.get('sufficiencyRuleRef')),
              ('scoreRevision', prediction.get('scoreRevision')),
              ('canonicalChartId', prediction.get('canonicalChartId')),
              ('evidenceRefs', evidence.get('evidenceRefs'))]
    lines.extend([_table(['个人预测字段', '当前值'], fields), '',
                  '这些值是个人预测模型估计；reliability 不是目标成功率，训练价值仍须独立结构和专用 evaluator。',
                  '即使 targetIdentityExcluded=True，也只说明当前预测的输入处理，不代表独立泛化效果已经验证。'])
    limitations = context.get('limitations', evidence.get('limitations', prediction.get('limitations')))
    lines.extend(['补充限制：' + _cell(limitations) + '。', ''])
    return lines


def _fit(row, details):
    fit = _map(_map(_map(row.get('qualityR16')).get('signals')).get('sixDimensionFit'))
    match = _map(details.get('sixDimensionMatch'))
    if fit:
        return f'{fit.get("band", "unknown")} / {fit.get("source", "unknown")}'
    if match:
        return f'{match.get("band", "unknown")} / {match.get("status", "unknown")}'
    strict = row.get('is_in_strict_range')
    return 'M0 strict' if strict is True else 'M0 loose' if strict is False else 'unknown'


def _rationale(row, details):
    context = _context(row)
    reasons = _map(row.get('qualityR16')).get('reasons', [])
    base = '；'.join(QUALITY_REASONS.get(str(reason), '其他排序依据（详见完整 JSON）')
                    for reason in reasons) if reasons else '沿用个人候选匹配；无额外否决证据'
    if row.get('cohortDiscoveryR15', {}).get('role') == 'ordinary_reference':
        base += '；扩展参考，未证明训练替代或 Ready-Now'
    if context:
        base += '；' + PERSONAL_LABELS.get(context.get('personalAssessment'), PERSONAL_LABELS['unknown'])
    if _availability_note(details):
        base = _availability_note(details) + '；' + base
    return base


def _daily(row, model):
    calibration = _map(_context(row).get('calibration'))
    if model not in ('M2', 'M3') or not calibration:
        return '无数值调整'
    return f'{calibration.get("suggestedTargetScore")} ({calibration.get("direction")}; gap {calibration.get("practiceGap")})'


def _q(row):
    ref = _distribution(row)
    if not ref:
        return 'unavailable'
    return (f'{ref.get("q25")}/{ref.get("q50")}/{ref.get("q75")}; '
            f'n={ref.get("distinctPlayerCount")}, ESS={ref.get("effectiveSampleSize")}')


def _positions(row):
    context = _context(row)
    pb = POSITION_LABELS.get(_map(context.get('currentPosition')).get('band'), '未知')
    target = POSITION_LABELS.get(_map(context.get('targetPosition')).get('band'), '未知')
    personal = PERSONAL_LABELS.get(context.get('personalAssessment'), PERSONAL_LABELS['unknown'])
    gap = context.get('signedGap')
    return f'PB：{pb}；目标：{target}；{personal}；分差：{gap if gap is not None else "未知"}'


def _readiness_reason(row, details, priorities):
    group, readiness, explanation = _group(row, details, priorities)
    effective = priorities.get(canonical(row), row)
    evaluation = _map(effective.get('actionability'))
    reason = evaluation.get('reasonCodes', [])
    missing = evaluation.get('missingEvidence', [])
    return f'{group} / {readiness}; {explanation}; reasons={reason}; missing={missing}'


def _slates(report):
    historical = _historical(report)
    lines = ['# BOT-R1.7 真实歌曲推荐清单', '',
             '全部入口使用同一份当前输入。先完成全池算法再展示 Top20；数量不足不补齐。',
             'Cohort 是群体 PB 分布，不是个人成功率。六维匹配和 Core 预测不能单独证明训练收益。',
             'A 直接使用专用 evaluator 和最终组合；B/C/D 只展示显式契约分类，缺少分类时保留“未分组”。',
             '标有“原评价历史项”的歌曲只作当前输出对照，不要求重填原25条。', '']
    lines.extend(['组别沿用 B4：' + '；'.join(f'{key}={value}' for key, value in GROUPS.items()) + '。',
                  'B 需要具体收益及 ready/stretch；C 需要有效长期目标和路径；D 只用于可用谱面的探索。', ''])
    latest = _map(report.get('latestIntelligence'))
    status = _map(report.get('status'))
    lines.extend([f'当前正式 Rating：{_cell(latest.get("rating"))}；六维：{_cell(latest.get("sixDimensions"))}。',
                  f'代码验证：{_cell(status.get("codeValidation"))}；Owner 验收：'
                  f'{_cell(status.get("ownerReview", status.get("ownerReviewPending")))}。', ''])
    for mode, run in report.get('runs', {}).items():
        for model in MODELS:
            rows = _rows(run, model)
            priority = _priority(run, model, _map(_map(report.get('rowDetails')).get(mode)))
            ready = sum(_map(row.get('actionability')).get('readiness') == 'ready_now' for row in priority.values())
            lines.extend([f'## {mode} · {model}', '',
                          f'展示 {len(rows)} 首；A {len(priority)} 首 / Ready-Now {ready} 首；'
                          + (f'比例 {ready / len(priority):.0%}。' if priority else '比例 null（合法空组）。'), ''])
            if model == 'M0':
                lines.extend(['M0 的 Cohort 和目标位置为同谱旁列证据，不参与 M0 算法或改变原目标。', ''])
            table = []
            for rank, row in enumerate(rows, 1):
                chart = canonical(row)
                details = _details(report, mode, chart, model)
                row = _with_side_context(row, details, model)
                table.append([rank, _title(row, details), chart,
                    f'{COURSES.get(row.get("level"), "unknown")} / {_star(row, details)}',
                    _pb(row, details), _crown(row, details), row.get('target_score'), _daily(row, model),
                    _q(row), _positions(row), _fit(row, details), _technical(row, details),
                    _rationale(row, details), _readiness_reason(row, details, priority),
                    '原评价历史项；不重审' if chart in historical else '本批当前候选'])
            lines.extend([_table(['#', '歌曲 / 谱面入口', 'Canonical Chart ID', '难度 / 星级', 'PB', '皇冠',
                'Bot 原目标', '独立日常建议', 'Q25/Q50/Q75；样本', '位置与差距', '六维匹配', '训练 / 技术',
                '推荐理由', '组 / readiness / 原因', '评价范围'], table), ''])
    return '\n'.join(lines)


def select_detailed_cases(report, limit=10):
    """Deterministic review coverage, never interpret selection as model benefit."""
    historical = _historical(report)
    requested = report.get('detailedCases')
    candidates = []
    if requested:
        candidates = [dict(case) for case in requested]
    else:
        for mode, run in report.get('runs', {}).items():
            base = {canonical(row): index for index, row in enumerate(_rows(run, 'M0'), 1)}
            for model in ('M3', 'M2', 'M1'):
                for index, row in enumerate(_rows(run, model), 1):
                    chart = canonical(row)
                    context = _context(row)
                    target_flag = context.get('personalAssessment') in ('too_high', 'too_low')
                    changed = base.get(chart) != index
                    has_cohort = bool(_distribution(row))
                    reason = '个人证据目标高/低' if target_flag else '排名或入选变化' if changed else 'Cohort 参考对照' if has_cohort else '无 Cohort 对照'
                    candidates.append(dict(mode=mode, chart=chart, reason=reason,
                                           selectionPriority=0 if target_flag else 1 if changed else 2 if has_cohort else 3))
        candidates.sort(key=lambda item: item['selectionPriority'])
    chosen, seen = [], set()
    # Spread modes within equal selection priority; do not create fake cases
    # to satisfy 8-12 when fewer novel real candidates are available.
    mode_counts = {}
    while candidates and len(chosen) < limit:
        index = min(range(len(candidates)), key=lambda i: (
            candidates[i].get('selectionPriority', 0), mode_counts.get(candidates[i].get('mode'), 0), i))
        case = candidates.pop(index)
        chart, mode = case.get('chart'), case.get('mode')
        run = _map(_map(report.get('runs')).get(mode))
        if chart in historical or chart in seen or not any(_find(run, model, chart)[0] for model in MODELS):
            continue
        rows = {model: _find(run, model, chart)[0] for model in MODELS}
        case['caseId'] = case.get('caseId', f'r17:{mode}:{chart}')
        case['exactReviewKey'] = case.get('exactReviewKey') or sha256(json.dumps(
            dict(mode=mode, chart=chart, rows=rows, details=_details(report, mode, chart)), ensure_ascii=False, sort_keys=True,
            separators=(',', ':')).encode()).hexdigest()
        chosen.append(case)
        seen.add(chart)
        mode_counts[mode] = mode_counts.get(mode, 0) + 1
    return chosen


def _case_table(report, case):
    mode, chart = case['mode'], case['chart']
    run = report['runs'][mode]
    table = []
    for model in MODELS:
        details = _details(report, mode, chart, model)
        row, rank = _find(run, model, chart)
        if row is None:
            table.append([model, rank, *(['—'] * 10)])
            continue
        row = _with_side_context(row, details, model)
        model_label = 'M0（Cohort/位置为旁列证据，不参与 M0）' if model == 'M0' else model
        table.append([model_label, rank, _pb(row, details), _crown(row, details), row.get('target_score'),
            _daily(row, model), _q(row), _positions(row), _fit(row, details), _technical(row, details),
            _rationale(row, details), _readiness_reason(row, details, _priority(
                run, model, _map(_map(report.get('rowDetails')).get(mode))))])
    return _table(['模型', '当前排名', 'PB', '皇冠', '原目标', '日常建议', '群体分位数与样本',
                   '位置 / 分差', '六维', '技术 / 训练', '理由', '组 / readiness / 原因'], table)


def _analysis(report, cases):
    lines = ['# BOT-R1.7 目标与推荐详细分析', '',
             '下列案例用于新一轮人工验收；排除原25条涉及的谱面。选择依据是变化和证据覆盖，不代表效果改善。',
             '“过高/过低/合理”只有独立个人证据通过原专用 evaluator 时才成立；群体位置保留独立描述。',
             f'本批可用新案例 {len(cases)} 条；不足时保留实际数量。', '']
    for index, case in enumerate(cases, 1):
        run = report['runs'][case['mode']]
        row = next(_find(run, model, case['chart'])[0] for model in MODELS if _find(run, model, case['chart'])[0])
        details = _details(report, case['mode'], case['chart'])
        lines.extend([f'## {index}. {_title(row, details)} · {case["chart"]}', '',
            f'入口：{case["mode"]}；选择原因：{case.get("reason", "指定真实案例")}。',
            f'当前可用性：{_cell(details.get("availability"))}；{_availability_note(details) or "当前目录可用"}。',
            f'目录依据：{_cell(details.get("availabilityEvidence"))}。',
            f'caseId: `{case["caseId"]}`；exactReviewKey: `{case["exactReviewKey"]}`。', '',
            _case_table(report, case), '',
            '请分别判断目标合理性、技术前提和训练价值。群体参考不提供成功概率；未入 Top20 不等于歌曲不可玩。', ''])
        lines.extend(_structure_lines(details))
        lines.extend(_personal_prediction_lines(details))
    return '\n'.join(lines)


def _acceptance(report, cases):
    lines = ['# BOT-R1.7 Owner 验收', '',
             '本文件为私有填写模板，所有评价字段保持空白。只评本批新案例，不重填原25条；这些评价尚不是实际达成率。',
             '逐条参考 detailed-score-analysis.md；完整清单见 real-song-recommendations.md。', '',
             '整体合理性、目标、兴趣、技术不匹配、训练价值分别填写；空白表示未评价，不推断默认标签。', '']
    rows = []
    for case in cases:
        for model in MODELS:
            rows.append([case['caseId'], case['exactReviewKey'], case['chart'], model, '', '', '', '', '', ''])
    # Empty cells are intentional, rather than the generic unknown renderer.
    headers = ['caseId', 'exactReviewKey', '谱面', '模型', '整体合理性', '目标高/合适/低',
               '兴趣/暂缓', '技术不匹配', '训练价值', '说明']
    lines.extend(['| ' + ' | '.join(headers) + ' |', '|' + '|'.join('---' for _ in headers) + '|',
                  *['| ' + ' | '.join(_cell(value) if value != '' else '' for value in row) + ' |' for row in rows],
                  '', '## 模型整体验收', '',
                  '| 模型 | 接受 / 拒绝 / 继续实验 | 主要收益 | 主要问题 | 必要条件 |',
                  '|---|---|---|---|---|', *[f'| {model} | | | | |' for model in MODELS], '',
                  '验收通过不触发部署或替换生产默认；真实接受率与目标达成需后续独立观察。'])
    return '\n'.join(lines)


def render_documents(report):
    """Return filename -> UTF-8 Markdown text; caller owns private permissions.

    Required: runs[mode] containing run_models_r16 outputs. Optional rowDetails
    enriches titles/stars/crowns/technical facts; it never replaces row PB/goal.
    historicalCases may contain canonical IDs or {canonicalChartId, caseId,...}.
    detailedCases [{mode, chart, reason}] can select up to twelve explicit cases;
    otherwise ten deterministic novel cases are selected from actual outputs.
    """
    limit = min(12, len(report.get('detailedCases', []))) if report.get('detailedCases') else 10
    cases = select_detailed_cases(report, limit=limit)
    return {'real-song-recommendations.md': _slates(report),
            'detailed-score-analysis.md': _analysis(report, cases),
            'owner-acceptance.md': _acceptance(report, cases)}
