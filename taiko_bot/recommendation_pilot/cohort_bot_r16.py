"""Explicit R1.6 Bot bridge; private bundles bind the unchanged player input."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .actionability import compose_priority
from .bot import parse_request, render
from .cohort_bot_r15 import MAX_BUNDLE_BYTES, _reference_lines, _rows
from .cohort_models_r14 import canonical
from .cohort_models_r16 import run_models_r16
from .review_adapter_r12 import digest

SCHEMA = 'bot-r1.6-experiment-bundle/1'


def parse_cohort_request(tail):
    parts = tail.split()
    if len(parts) < 4 or parts[:2] != ['试点', 'R1.6'] or parts[2] not in ('M0', 'M1', 'M2', 'M3', 'R1.3'):
        raise ValueError('用法：推荐歌曲 试点 R1.6 M0/M1/M2/M3/R1.3 综合/冲分/皇冠/专项/自由探索')
    return replace(parse_request(' '.join(['试点', 'M0', *parts[3:]])),
                   model='R13' if parts[2] == 'R1.3' else parts[2])


def prepare_cohort(rows, *, current, catalog_revision, request, bundle_path=None, as_of=None):
    now = as_of or datetime.now(timezone.utc)
    fallback = dict(models={name: deepcopy(rows) for name in ('M0', 'M1', 'M2', 'M3', 'R13')},
                    audit={}, fallback='M0')
    if not bundle_path:
        return fallback, 'R16_BUNDLE_UNAVAILABLE', {}
    try:
        with Path(bundle_path).open('rb') as handle:
            raw = handle.read(MAX_BUNDLE_BYTES + 1)
        if len(raw) > MAX_BUNDLE_BYTES:
            return fallback, 'R16_BUNDLE_TOO_LARGE', {}
        bundle = json.loads(raw)
        if not isinstance(bundle, dict) or bundle.get('schema') != SCHEMA:
            return fallback, 'R16_SCHEMA_MISMATCH', {}
        if bundle.get('currentFingerprint') != digest(current) or bundle.get('catalogRevision') != catalog_revision:
            return fallback, 'R16_INPUT_CHANGED', {}
        generated = datetime.fromisoformat(bundle['generatedAt'])
        if not generated.tzinfo or not timedelta(0) <= now - generated <= timedelta(days=30):
            return fallback, 'R16_BUNDLE_TIME_INVALID', {}
        entry = bundle['modes'][request.target_key or 'six:' + request.basis]
        if not isinstance(entry, dict) or entry.get('baselineHash') != digest(rows):
            return fallback, 'R16_CANDIDATES_CHANGED', {}
        mappings = {key: entry.get(key, {}) for key in
                    ('evidenceByChart', 'technicalByChart', 'personalByChart', 'metadataByChart')}
        pool, r13 = entry.get('candidatePool'), entry.get('r13Rows')
        if not all(isinstance(value, dict) for value in mappings.values()) or not _rows(pool) or not _rows(r13):
            return fallback, 'R16_CONTEXT_INVALID', {}
        result = run_models_r16(rows, candidate_pool=pool, r13_rows=r13,
            evidence_by_chart=mappings['evidenceByChart'], technical_by_chart=mappings['technicalByChart'],
            personal_by_chart=mappings['personalByChart'], metadata_by_chart=mappings['metadataByChart'], as_of=now)
        return result, 'R16_BOUND', mappings['evidenceByChart']
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return fallback, 'R16_BUNDLE_INVALID', {}


def _context_lines(index, row, *, show_calibration=True):
    context = row.get('targetContextR16')
    if not isinstance(context, dict):
        return [f'{index}. 个人目标判断 unknown；没有独立个人预测时不替换原目标。']
    band = {'below_q25': '低于 Q25', 'within_iqr': '位于 Q25–Q75', 'above_q75': '高于 Q75'}
    pb_position = band.get(context.get('currentPosition', {}).get('band'), 'unknown')
    target_position = band.get(context.get('targetPosition', {}).get('band'), 'unknown')
    assessment = {'too_high': '过高', 'too_low': '过低', 'reasonable': '合理'}.get(
        context.get('personalAssessment'), 'unknown')
    gap = context.get('signedGap')
    lines = [f'{index}. PB 位置 {pb_position}；原目标位置 {target_position}；'
             f'原目标与 PB 分差 {gap if gap is not None else "unknown"}。',
             f'个人目标判断：{assessment}；群体偏离不等于个人目标过高或过低。']
    calibration = context.get('calibration')
    if show_calibration and isinstance(calibration, dict):
        direction = {'lower': '下调', 'higher': '上调'}.get(calibration.get('direction'), '调整')
        lines.append(f"独立个人证据支持的可选日常目标：{calibration.get('suggestedTargetScore')}"
                     f"（{direction}；距 PB {calibration.get('practiceGap')}）；"
                     f"Bot 原目标 {context.get('originalTargetScore')} 保留，非个人成功概率。")
    return lines


def render_cohort(result, request, *, status, references=None, token=None):
    rows = result['models'][request.model]
    text = render(rows, request, token=token)
    if request.model == 'M0':
        return text
    text = text.replace('\n本次使用 M0：未启用或没有可靠的匹配群体证据。', '')
    start = (request.page - 1) * 5
    visible = rows[start:start + 5]
    lines = [text, 'R1.6 ' + status + '；完整候选池排序和组合后分页。']
    if status != 'R16_BOUND':
        lines.append('私有对照输入不可用，本次完整回退 M0。')
    elif request.model == 'R13':
        lines.append('冻结的 R1.3 输出对照。')
    else:
        for index, row in enumerate(visible, start + 1):
            if row.get('cohortDiscoveryR15', {}).get('role') == 'ordinary_reference':
                lines.append(f'{index}. 扩展候选参考；不代表已验证的训练替代或 Ready-Now。')
            evidence = row.get('cohortR16') or (references or {}).get(canonical(row), {})
            evidence = evidence if isinstance(evidence, dict) else {}
            distribution = evidence.get('distribution')
            if evidence.get('status') == 'available' and isinstance(distribution, dict):
                lines.extend(_reference_lines(index, row, evidence, distribution))
            else:
                lines.append(f'{index}. Cohort unavailable；不添加群体推断。')
            lines.extend(_context_lines(index, row, show_calibration=request.model in ('M2', 'M3')))
        if request.model in ('M2', 'M3') and any(
                row.get('targetContextR16', {}).get('calibration') for row in visible):
            lines.append('现有文本反馈关联 Bot 原目标；可选日常建议单独对照，暂不单独采集反馈。')
    visible_charts = {canonical(row) for row in visible}
    priority_pool = result.get('audit', {}).get(request.model, {}).get('priority', visible)
    priority = compose_priority([row for row in priority_pool if canonical(row) in visible_charts], limit=5)
    ready = sum(row['actionability']['readiness'] == 'ready_now' for row in priority)
    lines.append(f'A 优先尝试：{len(priority)}首，Ready-Now {ready}首；至少50%硬门槛，证据不足允许空组。')
    visible_indices = {canonical(row): index for index, row in enumerate(visible, start + 1)}
    for row in priority:
        index = visible_indices[canonical(row)]
        readiness = {'ready_now': 'Ready-Now', 'reasonable_stretch': 'Reasonable-Stretch'}[
            row['actionability']['readiness']]
        if row.get('actionRole') == 'separate_daily_calibration':
            target = f"日常目标 {row.get('target_score')}（Bot 原目标 {row.get('originalTargetScore')} 保留）"
        elif row.get('target_score') is not None:
            target = f"原目标 {row['target_score']}"
        else:
            action = row.get('action', {})
            target = '专用动作 ' + str(action.get('subtype', 'unknown'))
        lines.append(f'A · 第{index}项：{target}；{readiness}。')
    return '\n'.join(lines)
