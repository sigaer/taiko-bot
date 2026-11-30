"""Private R1.7.1 final review: presentation only, no model or group mutation."""
from math import isfinite

from scripts.recommendation_pilot import render_r17 as previous
from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical

MODELS = previous.MODELS
PERSONAL_LABELS = {
    'too_low': '实验策略标记：原目标增量相对 Core 稳定分估计偏小',
    'too_high': '实验策略标记：原目标超过当前个人模型支持范围',
    'reasonable': '原目标在当前个人模型及专用证据支持范围内',
    'unknown': '个人目标证据未知',
}


def _map(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _position(score, distribution):
    values = [distribution.get(key) for key in ('q25', 'q50', 'q75')]
    if not _number(score) or not all(_number(value) for value in values) or values != sorted(values):
        return '未知'
    return '低于Q25' if score < values[0] else '高于Q75' if score > values[2] else 'Q25–Q75'


def _daily(row, model):
    value = _map(previous._context(row).get('calibration')).get('suggestedTargetScore')
    return value if model in ('M2', 'M3') and _number(value) else None


def _target(row):
    return row.get('target_score') if row.get('target_score') is not None else row.get('target_key')


def _positions(row, details, model):
    distribution = previous._distribution(row)
    pb, original, daily = previous._pb(row, details), row.get('target_score'), _daily(row, model)
    return (f'PB：{_position(pb, distribution)}；原目标：{_position(original, distribution)}；'
            f'日常建议：{_position(daily, distribution) if daily is not None else "无"}')


def _gaps(row, details, model):
    pb, target, daily = previous._pb(row, details), row.get('target_score'), _daily(row, model)
    delta = lambda value: f'{value-pb:+,}' if _number(value) and _number(pb) else '未知'
    return f'原目标 {delta(target)}；日常 {delta(daily) if daily is not None else "无"}'


def _reason(row, model):
    reasons = _map(row.get('qualityR16')).get('reasons', [])
    text = '；'.join(previous.QUALITY_REASONS.get(reason, reason) for reason in reasons)
    assessment = previous._context(row).get('personalAssessment', 'unknown')
    result = (text+'；' if text else '沿用当前个人匹配；') + PERSONAL_LABELS.get(assessment, PERSONAL_LABELS['unknown'])
    fit = _map(_map(_map(row.get('qualityR16')).get('signals')).get('sixDimensionFit'))
    if fit:
        result += f'；六维匹配 {fit.get("band", "unknown")}'
    if model == 'M2':
        result += '；M2仅评估目标，保留原候选顺序；群体位置不参与重排'
    if model in ('M1','M3') and row.get('qualityR16'):
        result += '；同一质量层内的难度/course、星级、能力方向多样性可能影响次序；Cohort 未证明该曲更适合'
    return result


def _readiness(row, details, priorities):
    group, readiness, reason = previous._group(row, details, priorities)
    effective = priorities.get(canonical(row), row)
    evaluation = _map(effective.get('actionability')) or _map(previous._context(row).get('originalActionability'))
    return (f'{group} / {readiness}；{reason}；'
            f'evaluator={evaluation.get("evaluatorId", "unknown")}；'
            f'reasons={evaluation.get("reasonCodes", [])}；missing={evaluation.get("missingEvidence", [])}')


def _rank(rows, chart):
    return next((index for index, row in enumerate(rows, 1) if canonical(row) == chart), None)


def _find(rows, chart):
    return next((row for row in rows if canonical(row) == chart), None)


def _priority(report, mode, run, model):
    return previous._priority(run, model, _map(_map(report.get('rowDetails')).get(mode)))


def _a_text(priority):
    ready = sum(_map(row.get('actionability')).get('readiness') == 'ready_now' for row in priority.values())
    stretch = sum(_map(row.get('actionability')).get('readiness') == 'reasonable_stretch' for row in priority.values())
    return f'A {len(priority)} 首：Ready-Now {ready} / Stretch {stretch}；比例 ' + (f'{ready/len(priority):.0%}' if priority else 'null（合法空组）')


def _slates(report):
    lines = ['# BOT-R1.7.1 最终真实歌曲清单', '',
        '所有入口使用同一份当前输入；完整候选池处理后展示最多20首，不因数量放宽证据。',
        '本轮仅在组合前应用共同目录可用性过滤。M0 原算法与 rawModels.M0 原始20首保留；最终 M0 仅过滤，不扩池补位，因此可以只有19首。',
        'Cohort 位置不是成功率或难度等级；高于 Q75 不表示个人不可达。原目标保留，日常建议是单独实验动作。',
        '“增量偏小”来自既有25%实验策略，不证明原里程碑不值得尝试；Core 可靠度也不是成功率。',
        'A/B/C/D 沿用既有 B4 专用契约；A 至少50% Ready-Now，其余最多50% Stretch；无证据不补组。',
        '原25条历史评价不重新填写。本轮仅进行一次最终 Owner 验收。', '']
    lines += ['组别：'+'；'.join(f'{key}={value}' for key,value in previous.GROUPS.items())+'。', '']
    latest = _map(report.get('latestIntelligence'))
    lines += [f'当前 Bot Rating：{previous._cell(latest.get("rating"))}；六维：{previous._cell(latest.get("sixDimensions"))}。', '']
    historical = previous._historical(report)
    for mode, run in report.get('runs', {}).items():
        for model in MODELS:
            rows = _map(run.get('models')).get(model, [])
            priority = _priority(report, mode, run, model)
            lines += [f'## {mode} · {model}', '', f'最终展示 {len(rows)} 首；{_a_text(priority)}。', '']
            if model == 'M0':
                raw_count = len(_map(run.get('rawModels')).get('M0', rows))
                lines += [f'原 M0 输出 {raw_count} 首；当前交付 {len(rows)} 首。旁列 Cohort/个人证据不参与 M0 原排序或目标。', '']
            table = []
            for index, original in enumerate(rows, 1):
                chart = canonical(original); details = previous._details(report, mode, chart, model)
                row = previous._with_side_context(original, details, model)
                daily = _daily(row, model)
                table.append([index, previous._title(row, details), chart,
                    f'{previous.COURSES.get(row.get("level"), "unknown")} / {previous._star(row, details)}',
                    previous._pb(row, details), previous._crown(row, details), _target(row),
                    daily if daily is not None else '无数值调整', _gaps(row, details, model),
                    previous._q(row), _positions(row, details, model), previous._fit(row, details),
                    previous._technical(row, details), _reason(row, model), _readiness(row, details, priority),
                    '原评价历史项；不重审' if chart in historical else '当前候选；仅本轮最终验收'])
            lines += [previous._table(['#', '歌曲 / 谱面入口', 'Canonical Chart ID', '难度 / 星级',
                'PB', '皇冠', 'Bot 原目标', '独立日常建议', 'PB分差', 'Q25/Q50/Q75；样本',
                'PB / 原目标 / 日常建议位置', '六维匹配', '训练 / 技术证据', '推荐理由',
                'A/B/C/D / readiness / 专用证据', '评价范围'], table), '']
    return '\n'.join(lines)+'\n'


def _focus_mode(report, chart):
    options = []
    for index, (mode, run) in enumerate(report.get('runs', {}).items()):
        details = previous._details(report, mode, chart)
        rows = [row for model in MODELS for row in _map(run.get('models')).get(model, [])]
        old = [row for model in MODELS for row in _map(run.get('beforeModels')).get(model, [])]
        full = [row for model in MODELS for row in _map(run.get('evaluatedModels')).get(model, [])]
        if not any(canonical(row) == chart for row in rows+old+full) and not details:
            continue
        structure = bool(_map(_map(details.get('technicalStructure')).get('features')))
        relevant = _map(_map(details.get('technical')).get('technicalRelevance')).get('status') == 'supported'
        selected = any(canonical(row) == chart for row in rows+old)
        options.append(((not (mode.startswith('six:') and structure and relevant),
                         mode != 'goku', not selected, index), mode))
    return min(options)[1] if options else None


def _changes(report):
    rows, changes = [], []
    for mode, run in report.get('runs', {}).items():
        for model in MODELS:
            before = _map(run.get('beforeModels')).get(model, [])
            after = _map(run.get('models')).get(model, [])
            a, b = {canonical(r):r for r in before}, {canonical(r):r for r in after}
            common = set(a)&set(b)
            changed = sum(_target(a[c]) != _target(b[c]) for c in common)
            adjusted = []
            for source in (before, after):
                values = {'higher':0, 'lower':0}
                for row in source:
                    daily = _daily(row, model); target = row.get('target_score')
                    if daily is not None and _number(target) and daily != target:
                        values['higher' if daily > target else 'lower'] += 1
                adjusted.append(values)
            priority = _priority(report, mode, run, model)
            rows.append([mode, model, f'{len(before)} → {len(after)}', len(set(b)-set(a)), len(set(a)-set(b)),
                sum(_rank(before,c) != _rank(after,c) for c in common), changed,
                f'上调 {adjusted[0]["higher"]}→{adjusted[1]["higher"]}；下调 {adjusted[0]["lower"]}→{adjusted[1]["lower"]}',
                _a_text(priority)])
            details = []
            for chart in dict.fromkeys([*a, *b]):
                left, right = _rank(before,chart), _rank(after,chart)
                if left == right:
                    continue
                item = b.get(chart) or a[chart]
                detail = previous._details(report,mode,chart,model)
                kind = '新增' if left is None else '移出' if right is None else '排名变化'
                details.append([kind,previous._title(item,detail),chart,
                                left if left is not None else '未展示',right if right is not None else '未展示'])
            if details:
                changes += [f'### {mode} · {model}：实际清单变化', '',
                    previous._table(['变化','真实歌曲/查看入口','Canonical Chart ID','之前排名','最终排名'],details),'']
    summary = previous._table(['入口', '模型', '展示前→后', '新增', '移出', '保留项排名变化',
        '保留项原目标数值变化', '展示日常建议数量', '最终 A 组成'], rows)
    return '\n'.join([summary,'',*(changes or ['本轮同输入全部清单未发生新增、移出或排名变化。'])])


def _focus(report):
    lines = ['# BOT-R1.7.1 五首重点与同输入对照', '',
        '五首仅限定报告范围，不是算法歌曲特例。beforeModels 为本轮同输入、原 R1.6 输出；after 为应用共同可用性过滤后的最终清单。',
        '没有数值或排名变化就照实显示。解释更清楚不等于推荐效果改善；不可用谱面移出也不改写原 M0。', '', _changes(report), '']
    for item in report.get('focusCharts', []):
        chart = item if isinstance(item, str) else _map(item).get('canonicalChartId')
        if not chart:
            continue
        mode = _map(item).get('mode') if isinstance(item, dict) else None
        mode = mode if mode in report.get('runs', {}) else _focus_mode(report, chart)
        if mode is None:
            lines += [f'## {chart}', '', '当前输入无候选或证据，未补造目标。', '']
            continue
        run = report['runs'][mode]; details = previous._details(report, mode, chart)
        title = details.get('title') or chart
        lines += [f'## {title} · {chart}', '', f'主对照入口：{mode}。',
            '当前目录：'+(previous._availability_note(details) or '可用')+'。',
            '目录依据：'+previous._cell(details.get('availabilityEvidence'))+'。', '']
        table = []
        for model in MODELS:
            before = _map(run.get('beforeModels')).get(model, [])
            after = _map(run.get('models')).get(model, [])
            old_row, new_row = _find(before, chart), _find(after, chart)
            diagnostic = _find(_map(run.get('evaluatedModels')).get(model, []), chart)
            row = new_row or old_row or diagnostic
            if row is None:
                table.append([model, '无候选动作', '无候选动作', *(['—']*10)])
                continue
            detail = previous._details(report, mode, chart, model)
            row = previous._with_side_context(row, detail, model)
            previous_daily = _daily(previous._with_side_context(old_row, detail, model), model) if old_row else None
            daily = _daily(row, model) if new_row else None
            table.append([model, _rank(before,chart) or '未展示', _rank(after,chart) or '未展示',
                previous._title(row,detail)+f' · {previous.COURSES.get(row["level"], "unknown")} / {previous._star(row,detail)}',
                f'{previous._pb(row,detail)} / {previous._crown(row,detail)}',
                f'{_target(old_row) if old_row else "无"} → {_target(new_row) if new_row else "无"}',
                f'{previous_daily if previous_daily is not None else "无"} → {daily if daily is not None else "无"}',
                ('' if new_row else '原候选：')+_gaps(row,detail,model),
                previous._q(row), ('' if new_row else '原候选旁列证据：')+_positions(row,detail,model), _reason(row, model),
                _readiness(row,detail,_priority(report,mode,run,model)) if new_row else '未最终展示；不计入 A',
                previous._technical(row,detail)])
        lines += [previous._table(['模型','之前排名','最终排名','歌曲/难度/星级','PB/皇冠',
            '原目标前→后','展示日常建议前→后','原目标/日常建议PB分差','群体参考','独立位置','理由','最终分组/专用证据','训练证据'],table),'']
        lines += previous._structure_lines(details)
        lines += previous._personal_prediction_lines(details)
    return '\n'.join(lines)+'\n'


def _acceptance(report):
    status = _map(report.get('status'))
    lines = ['# BOT-R1.7.1 一次最终 Owner 验收', '',
        '请结合 real-song-recommendations.md 与 focus-chart-comparison.md 完成本轮一次整体验收。',
        '原25条评价不重发、不重新填写；五首重点是回归说明范围，不重复建立人工训练标签。',
        '空白保持未评价。代码通过、B4 合格及排序变化均不等于 Owner 已接受，也不是实际达成率或泛化验证。',
        '三项状态分开记录：', '',
        f'- Code Validation Passed：当前记录为 {previous._cell(status.get("codeValidation"))}；仅表示代码验证。',
        '- Real Recommendation Review Pending：真实推荐合理性等待本轮 Owner 验收。',
        f'- Owner Accepted / Owner Rejected：{previous._cell(status.get("ownerDecision")) if status.get("ownerDecision") else "尚未决定"}。', '',
        '本轮代码与材料交付后停止继续研究，等待 Owner 决定；不自动扩展下一轮实验。', '',
        '| 模型 | 接受 / 拒绝 / 继续实验 | 目标建议合理性 | 排序与多样性 | 训练与技术证据 | 主要问题 / 条件 |',
        '|---|---|---|---|---|---|', *[f'| {model} | | | | | |' for model in MODELS], '',
        'RESTART 等低增量标记只表示实验策略比较；可保留原里程碑，亦可拒绝额外日常建议。',
        '验收不触发生产默认替换、部署、合并或 Release。']
    return '\n'.join(lines)+'\n'


def render_documents(report):
    """Return private Markdown strings; caller handles permissions and writing."""
    return {'real-song-recommendations.md': _slates(report),
            'focus-chart-comparison.md': _focus(report),
            'owner-acceptance.md': _acceptance(report)}
