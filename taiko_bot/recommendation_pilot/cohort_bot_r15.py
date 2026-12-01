"""Explicit R1.5 Bot experiment backed by a current-input-bound private bundle."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .actionability import compose_priority
from .bot import parse_request, render
from .cohort_models_r14 import canonical
from .cohort_models_r15 import run_models_r15
from .review_adapter_r12 import digest

SCHEMA = 'bot-r1.5-experiment-bundle/1'
MAX_BUNDLE_BYTES = 64 * 1024 * 1024  # Full recalled pools exceed the old 20-row bundle size.


def parse_cohort_request(tail):
    parts = tail.split()
    models = ('M0', 'M1', 'M2', 'M3', 'R1.3', 'R1.4')
    if len(parts) < 4 or parts[:2] != ['试点', 'R1.5'] or parts[2] not in models:
        raise ValueError('用法：推荐歌曲 试点 R1.5 M0/M1/M2/M3/R1.3/R1.4 综合/冲分/皇冠/专项/自由探索')
    model = {'R1.3': 'R13', 'R1.4': 'R14'}.get(parts[2], parts[2])
    return replace(parse_request(' '.join(['试点', 'M0', *parts[3:]])), model=model)


def _rows(value):
    return isinstance(value, list) and all(isinstance(row, dict) for row in value)


def prepare_cohort(rows, *, current, catalog_revision, request, bundle_path=None, as_of=None):
    """Bind pool expansion to the same personal inputs and unmodified M0 rows."""
    now = as_of or datetime.now(timezone.utc)
    fallback = dict(models={model: deepcopy(rows) for model in ('M0', 'M1', 'M2', 'M3', 'R13', 'R14')},
                    audit={}, fallback='M0')
    if not bundle_path:
        return fallback, 'R15_BUNDLE_UNAVAILABLE', {}
    try:
        with Path(bundle_path).open('rb') as handle:
            raw = handle.read(MAX_BUNDLE_BYTES + 1)
        if len(raw) > MAX_BUNDLE_BYTES:
            return fallback, 'R15_BUNDLE_TOO_LARGE', {}
        bundle = json.loads(raw)
        if not isinstance(bundle, dict) or bundle.get('schema') != SCHEMA:
            return fallback, 'R15_SCHEMA_MISMATCH', {}
        if bundle.get('currentFingerprint') != digest(current) or bundle.get('catalogRevision') != catalog_revision:
            return fallback, 'R15_INPUT_CHANGED', {}
        generated = datetime.fromisoformat(bundle['generatedAt'])
        if not generated.tzinfo or not timedelta(0) <= now - generated <= timedelta(days=30):
            return fallback, 'R15_BUNDLE_TIME_INVALID', {}
        entry = bundle['modes'][request.target_key or 'six:' + request.basis]
        if not isinstance(entry, dict) or entry.get('baselineHash') != digest(rows):
            return fallback, 'R15_CANDIDATES_CHANGED', {}
        refs = entry.get('evidenceByChart', {})
        technical = entry.get('technicalByChart', {})
        pool, r13, r14 = entry.get('candidatePool'), entry.get('r13Rows'), entry.get('r14Models')
        if (not isinstance(refs, dict) or not isinstance(technical, dict)
                or not _rows(pool) or not _rows(r13) or not isinstance(r14, dict)
                or not all(_rows(r14.get(model)) for model in ('M1', 'M2', 'M3'))):
            return fallback, 'R15_CONTEXT_INVALID', {}
        result = run_models_r15(rows, candidate_pool=pool, r13_rows=r13,
                               evidence_by_chart=refs, technical_by_chart=technical, as_of=now)
        result['models']['R14'] = deepcopy(r14['M3'])
        return result, 'R15_BOUND', refs
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return fallback, 'R15_BUNDLE_INVALID', {}


def _position(value, distribution):
    if type(value) not in (int, float):
        return 'unknown'
    if value < distribution['q25']:
        return '低于 Q25'
    if value > distribution['q75']:
        return '高于 Q75'
    return '位于 Q25–Q75'


def render_cohort(result, request, *, status, references=None, token=None):
    """Paginate the completed ranking; no source quantile proves Ready-Now."""
    rows = result['models'][request.model]
    text = render(rows, request, token=token)
    if request.model == 'M0':
        return text
    text = text.replace('\n本次使用 M0：未启用或没有可靠的匹配群体证据。', '')
    start = (request.page - 1) * 5
    visible = rows[start:start + 5]
    lines = [text, 'R1.5 ' + status + '；Cohort、个人目标和技术训练证据分别判断。']
    if status != 'R15_BOUND':
        lines.append('私有对照输入不可用，本次完整回退 M0。')
    elif request.model in ('R13', 'R14'):
        lines.append('冻结的 ' + {'R13': 'R1.3', 'R14': 'R1.4 M3'}[request.model] + ' 输出对照。')
    else:
        for index, row in enumerate(visible, start + 1):
            if row.get('cohortDiscoveryR15', {}).get('role') == 'ordinary_reference':
                lines.append(f'{index}. 扩展候选参考；不代表已验证的训练替代或 Ready-Now。')
            evidence = (references or {}).get(canonical(row), {})
            evidence = evidence if isinstance(evidence, dict) else {}
            distribution = evidence.get('distribution')
            if evidence.get('status') != 'available' or not isinstance(distribution, dict):
                lines.append(f'{index}. Cohort unavailable；不添加群体推断。')
                continue
            lines.extend(_reference_lines(index, row, evidence, distribution))
    priority = compose_priority(visible, limit=5)
    ready = sum(row['actionability']['readiness'] == 'ready_now' for row in priority)
    lines.append(f'A 优先尝试：{len(priority)}首，Ready-Now {ready}首；至少50%硬门槛，证据不足允许空组。')
    return '\n'.join(lines)


def _reference_lines(index, row, evidence, distribution):
    provenance = evidence.get('provenance') or {}
    query = evidence.get('ratingQuery') or provenance.get('ratingQuery') or distribution.get('ratingQuery') or {}
    lines = [f"{index}. {evidence.get('grade', 'Limited')} 原始观测群体 PB："
             f"Q25 {distribution['q25']} / Q50 {distribution['q50']} / Q75 {distribution['q75']}；"
             f"n {distribution['distinctPlayerCount']} / ESS {distribution['effectiveSampleSize']:.1f}；"
             f"IQR {distribution['iqr']}。"]
    lines.append('当前 Bot Rating ' + str(query.get('botRating', distribution.get('botRating', 'unknown')))
                 + '；源中心 ' + str(query.get('sourceRatingCenter', distribution.get('ratingCenter', 'unknown')))
                 + '；距离 ' + str(query.get('distance', distribution.get('ratingDistance', 'unknown')))
                 + ' / 带宽 ' + str(query.get('bandwidth', distribution.get('bandwidth', 'unknown'))) + '。')
    lines.append('使用现有中心的近邻参考；未重新匹配玩家、未重加权分位数。')
    lines.append('PB ' + _position(None if row.get('is_unplayed') is True else row.get('score'), distribution)
                 + '；原目标 ' + _position(row.get('target_score'), distribution)
                 + '；群体偏离不等于个人不可达，不替换个人目标。')
    lines.append('源 Revision ' + str(distribution.get('sourceRevision', 'unknown'))
                 + '；Snapshot ' + str(distribution.get('snapshotRevision', 'unknown')) + '。')
    lines.append('谱面 Revision：Agent ' + str(provenance.get('agentChartRevision', distribution.get('agentChartRevision', 'unknown')))
                 + ' / Bot ' + str(provenance.get('chartRevision', distribution.get('chartRevision', 'unknown')))
                 + '；保留差异供追溯，逻辑谱面按歌曲 ID 和难度对应。')
    lines.append('统计截止 ' + str(distribution.get('asOf', 'unknown'))
                 + '（源时区未知，不判断绝对数据年龄）；CI、匹配总体覆盖率未提供时为 unknown。')
    lines.append('群体 PB 分位数不是个人成功率或下一次成绩；FC/DF 仍需独立证据。')
    return lines
