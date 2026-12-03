"""Opt-in R1.2 text bridge; private feedback requires an exact current snapshot.

The explicitly configured bundle is a trusted local administrator input, never a
chat attachment or an alternate player-data source. Missing bindings abstain.
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from .bot import _safe_title, parse_request, render

SCHEMA = 'bot-r1.2-feedback-bundle/1'
USAGE = '用法：推荐歌曲 试点 R1.2 M0/A/B/C 综合/冲分/皇冠/专项/自由探索（可追加 第2页）'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def parse_refinement_request(tail):
    parts = tail.split()
    if len(parts) >= 2 and parts[0] == '试点' and parts[1] in ('R1.2-A', 'R1.2-B', 'R1.2-C'):
        parts = ['试点', 'R1.2', parts[1], *parts[2:]]
    if len(parts) < 4 or parts[:2] != ['试点', 'R1.2']:
        raise ValueError(USAGE)
    model = {'M0': 'M0', 'A': 'R1.2-A', 'B': 'R1.2-B', 'C': 'R1.2-C',
             'R1.2-A': 'R1.2-A', 'R1.2-B': 'R1.2-B', 'R1.2-C': 'R1.2-C'}.get(parts[2])
    if model is None:
        raise ValueError(USAGE)
    try:
        return replace(parse_request(' '.join(['试点', 'M0', *parts[3:]])), model=model)
    except ValueError:
        raise ValueError(USAGE) from None


def load_contexts(path, *, current, catalog_revision, request, rows, as_of):
    """Return only exact candidate contexts, without guessing identity from title.

    Returns a diagnostic separately from model rows, preserving exact M0 fallback.
    The snapshot digest binds all player input including metadata, not only scores.
    """
    if not path:
        return {}, 'PRIVATE_FEEDBACK_UNAVAILABLE'
    try:
        with Path(path).open('rb') as handle:
            raw = handle.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return {}, 'BUNDLE_TOO_LARGE'
        bundle = json.loads(raw)
        if not isinstance(bundle, dict) or bundle.get('schema') != SCHEMA:
            return {}, 'BUNDLE_SCHEMA_MISMATCH'
        if bundle.get('currentFingerprint') != digest(current):
            return {}, 'PLAYER_SNAPSHOT_MISMATCH'
        if bundle.get('catalogRevision') != catalog_revision:
            return {}, 'CATALOG_REVISION_MISMATCH'
        known = datetime.fromisoformat(bundle['knownAt'].replace('Z', '+00:00'))
        if not known.tzinfo or not as_of.tzinfo or not timedelta(0) <= as_of - known <= timedelta(days=30):
            return {}, 'BUNDLE_TIME_INVALID'
        mode = request.target_key or f'six:{request.basis}'
        contexts = bundle.get('contexts', {}).get(mode, {})
        if not isinstance(contexts, dict):
            return {}, 'BUNDLE_CONTEXT_INVALID'
        result = {digest(row): contexts[digest(row)] for row in rows
                  if isinstance(contexts.get(digest(row)), dict)}
        return result, 'EXACT_FEEDBACK_BOUND' if result else 'EXACT_FEEDBACK_UNAVAILABLE'
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {}, 'BUNDLE_INVALID'


def prepare_refinement(rows, *, current, catalog_revision, request, bundle_path=None, as_of=None):
    from .decision_r12 import run_refinement
    as_of = as_of or datetime.now(timezone.utc)
    contexts, status = load_contexts(bundle_path, current=current,
        catalog_revision=catalog_revision, request=request, rows=rows, as_of=as_of)
    return run_refinement(rows, contexts=contexts, as_of=as_of), status


def _cohort_lines(index, cohort):
    """Describe only an already verified result, never decode/enable a provider."""
    if not isinstance(cohort, dict) or cohort.get('status') != 'available':
        return []
    ref = cohort.get('distribution')
    if not isinstance(ref, dict):
        return []
    try:
        lines = [f"{index}. 同 Rating 群体横截面 PB：Q25 {ref['scoreQ25']:g} / Q50 {ref['scoreQ50']:g} / Q75 {ref['scoreQ75']:g}；"
                 f"独立玩家 {ref['distinctPlayerCount']} / ESS {ref['effectiveSampleSize']:g} / 覆盖 {ref['coverage']:.0%}。"]
        low, high = ref['medianCI']
        lines.append(f'{index}. 中位数不确定区间：{low:g}–{high:g}；不是个人下一次演奏分数或成功率。')
    except (KeyError, TypeError, ValueError):
        return []
    bands = {'below_q25': '低于 Q25', 'q25_to_q50': 'Q25–Q50 之间', 'at_q50': 'Q50',
             'q50_to_q75': 'Q50–Q75 之间', 'above_q75': '高于 Q75'}
    positions = []
    for key, label in (('currentPosition', '当前 PB'), ('targetPosition', '原目标')):
        position = cohort.get(key) or {}
        positions.append(f'{label}：{bands.get(position.get("band"), "无可靠记录")}')
    lines.append(f'{index}. ' + '；'.join(positions) + '；分位区间不等于精确百分位。')
    evidence = cohort.get('evidence') or {}
    lines.append(f"{index}. 群体来源：{_safe_title(ref.get('modelVersion', 'unknown'))} / "
                 f"{_safe_title(ref.get('snapshotRevision', 'unknown'))}；"
                 f"契约：{_safe_title(evidence.get('verificationRef', 'unknown'))}。")
    if (cohort.get('inverse') or {}).get('status') != 'available':
        lines.append(f'{index}. 达到目标者的 Rating 分布：unavailable；不能从上述条件分布反推。')
    return lines


def render_refinement(rows, request, *, token=None, binding_status=None):
    """Render independent evidence; absence of cohort does not erase B/C effects."""
    text = render(rows, request, token=token)
    if request.model == 'M0':
        text = text.replace('推荐试点 M0 ', '推荐试点 R1.2 M0 ', 1)
    text = text.replace('\n本次使用 M0：未启用或没有可靠的匹配群体证据。', '')
    if not rows and request.model in ('R1.2-B', 'R1.2-C'):
        text = text.replace('现有算法未返回符合条件的候选。',
                            'R1.2 未保留候选；不代表原算法没有候选，可用同模式 M0 查看对照。')
    start = (request.page - 1) * 5
    visible = rows[start:start + 5]
    extra = []
    available_cohort_count = 0
    if binding_status and binding_status != 'EXACT_FEEDBACK_BOUND':
        extra.append('当前快照没有可用的精确关联反馈；未关联候选保留 M0。')
    labels = {'reachability': '目标可达性', 'trainingValue': '训练价值',
              'technicalFit': '技术适配', 'interest': '兴趣', 'progressPotential': '成长空间'}
    status_labels = {'unknown': '证据不足', 'supported': '有证据支持', 'limited': '受限',
                     'blocked': '不满足', 'unavailable': '不可用'}
    for index, row in enumerate(visible, start + 1):
        refinement = row.get('refinement', {})
        signals = refinement.get('signals', {})
        parts = []
        for key, label in labels.items():
            value = signals.get(key, {})
            state = value.get('status', 'unknown') if isinstance(value, dict) else str(value)
            owner = isinstance(value, dict) and any(isinstance(reason, str) and reason.startswith('OWNER_')
                                                     for reason in value.get('reasonCodes', []))
            parts.append(f'{label}：{status_labels.get(state, "证据不足")}' + ('（人工意见，非预测）' if owner else ''))
        extra.append(f'{index}. ' + '；'.join(parts))
        if refinement:
            decision = refinement.get('decision', {})
            priority_label = {'normal': '保留', 'deprioritized': '降低优先级', 'excluded': '排除具体动作'}.get(decision.get('priority'), '证据不足')
            extra.append(f'{index}. 决策：{priority_label}；信号是证据判断，不是成功率。')
        cohort_lines = _cohort_lines(index, signals.get('cohort'))
        if cohort_lines:
            available_cohort_count += 1
            extra.extend(cohort_lines)
    if not available_cohort_count:
        extra.append('Cohort unavailable：本页没有通过全部契约的群体证据；不提供群体预测。')
    elif available_cohort_count < len(visible):
        extra.append('其余候选 Cohort unavailable；未显示的群体分布不代表零成绩。')
    # Dedicated evaluators remain the sole authority for A readiness.
    from .actionability import compose_priority
    eligible = [row for row in visible if not row.get('refinement') or
                (row['refinement'].get('decision', {}).get('readiness') in ('ready_now', 'reasonable_stretch')
                 and row['refinement']['decision']['readiness'] == row.get('actionability', {}).get('readiness')
                 and row['refinement'].get('decision', {}).get('priority') != 'excluded')]
    priority = compose_priority(eligible, limit=5)
    ready = sum(row['actionability']['readiness'] == 'ready_now' for row in priority)
    extra.append(f'A 优先尝试：{len(priority)}首（Ready-Now {ready}首；至少50%硬门槛，证据不足允许空组）。')
    extra.append('个人反馈仅关联本次快照和具体目标；兴趣不代表能力，训练价值不代表实际提升。')
    extra.append('五类新反馈先记录；通过精确关联反馈制品后才参与决策，不会自动修改六维画像。')
    return text + '\n' + '\n'.join(extra)
