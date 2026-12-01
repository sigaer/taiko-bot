"""Independent crown rubrics with a diverse, family-deduplicated six-goal slate."""
from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction

from taiko_bot.recommendation_pilot.actionability import _number
from .achievement_p2_inputs import prepare
from .contracts import EvidenceBundle, ModuleResult, QUOTAS, RecommendationAction, RecommendationLifecycle, plain
from .crown import FIELDS, LABELS, _count, _verified_attempts, is_completed, next_crown


def _attempt_observation(chart, kind):
    attempts = chart.evidence['crown_attempts']['evidence']['attempts']
    latest = max(attempts, key=lambda a: (datetime.fromisoformat(a['occurredAt']),a['attemptId']))
    if kind == 'clear':
        gap = dict(gauge=latest['gauge'], threshold=latest['clearRequirement'],
                   remaining=max(0, latest['clearRequirement']-latest['gauge']),
                   requirement_ref=latest['requirementRef'])
    elif kind == 'full_combo':
        gap = dict(bad=latest['ng'], combo_gap=latest['total']-latest['combo'])
    else:
        gap = dict(ok=latest['ok'], bad=latest['ng'], non_perfect=latest['ok']+latest['ng'])
    return dict(remaining_gap=gap, action_specific_evidence='verified_scoped_attempts',
                personal_capability=dict(observed_attempt_count=len(attempts)),
                difficulty_fit=dict(direct_evidence_on_this_chart=True, stars=chart.stars))


def _consistent_gauges(attempts, latest):
    fields=('gaugeMin','gaugeMax','clearRequirement','requirementRef')
    low,high,threshold,ref=(latest.get(field) for field in fields)
    if not ref or not all(_number(v) for v in (low,high,threshold)) or not low<=threshold<=high or low>=high:
        return False
    for attempt in attempts:
        gauge=attempt.get('gauge')
        if (tuple(attempt.get(field) for field in fields)!=(low,high,threshold,ref)
                or not _number(gauge) or not low<=gauge<=high
                or attempt.get('otherClearConditionsKnown') is not True
                or type(attempt.get('otherClearConditionsPassed')) is not bool
                or (gauge>=threshold and attempt['otherClearConditionsPassed'])):
            return False
    return True


def _clear_observation(snapshot, chart):
    """Use a verified past gauge window as direct practice evidence on the same score revision."""
    source = chart.evidence.get('crown_attempts')
    if not source:
        return None
    try:
        evidence = source['evidence']
        closed = datetime.fromisoformat(evidence['attemptWindow']['to'])
        now = datetime.fromisoformat(snapshot.as_of)
        if not closed <= now or now - closed > timedelta(days=30):
            return None
        if not _verified_attempts(snapshot,chart,'clear',as_of=closed):
            return None
        attempts = evidence['attempts']
        deadline = min(datetime.fromisoformat(a['occurredAt']) for a in attempts) + timedelta(days=30)
        if now > deadline:
            return None
        latest = max(attempts,key=lambda a: (datetime.fromisoformat(a['occurredAt']),a['attemptId']))
        if not _consistent_gauges(attempts,latest):
            return None
        gap = latest['clearRequirement'] - latest['gauge']
        if gap <= 0:
            return None
        fraction = gap / (latest['gaugeMax'] - latest['gaugeMin'])
        return dict(kind='clear',index=1-fraction,primary=fraction,secondary=-closed.timestamp(),
                    gap=f"魂槽 {latest['gauge']:g}，通关线 {latest['clearRequirement']:g}",
                    requirement=latest['requirementRef'],observedAt=closed.isoformat(),
                    evidenceValidUntil=deadline.isoformat())
    except (ValueError,TypeError,KeyError,AttributeError):
        return None


def _action(snapshot, chart, kind, core, b4, approved):
    status, goal = LABELS[kind]
    readiness = b4.get('actionability', {}).get('readiness')
    if b4:
        reason = '近期已核验的多次游玩记录支持尝试这一皇冠。'
        summary = '近期记录已接近目标' if readiness == 'ready_now' else '近期有接近目标的记录'
        confidence = '高' if readiness == 'ready_now' else '中'
    elif kind == 'clear':
        reason = f"最近一次可核验记录为{core['gap']}，其余通关条件已满足。"
        summary, confidence = '已核对本谱通关条件与多次魂槽记录', '中'
    elif approved and approved['kind'] == kind and core == approved['evidence']['details'].get('core'):
        # The same action-specific Core assessment still holds on the bound
        # input. Preserve the reviewed explanation and exactly its original evidence.
        reason = f'现有{goal}评估结合个人能力和谱面要求，成绩记录中的差距为{core["gap"]}。'
        summary, confidence = '皇冠状态及判定记录支持练习', '中'
    else:
        reason = f'已记录的判定差距为{core["gap"]}，个人能力通过此谱的{goal}维度检查。'
        summary = '依据不可数与最长连击差' if kind == 'full_combo' else '依据可、不可合计及个人精度能力'
        confidence = '中'
    details = dict(core=plain(core), readiness=readiness, b4ValidUntil=snapshot.as_of if b4 else None)
    if kind=='clear' and core.get('evidenceValidUntil'):
        details['evidenceValidUntil']=core['evidenceValidUntil']
    evidence = EvidenceBundle(confidence, summary, details, b4)
    return RecommendationAction('crown', chart.chart_id, kind, status, goal, reason, evidence,
                                RecommendationLifecycle(FIELDS[kind], 1))


def _choose(pools, families):
    """Take representatives of eligible types first; allocate the rest by pool depth.

    Maximum matching avoids losing a type when the best FC and DF share a
    family. A type's native rank orders its own charts exclusively. Remaining
    slots favor deeper eligible pools by unique families per next allocated seat.
    """
    cap = QUOTAS['crown']
    depth = {k: len({families[a.chart_id] for a in p}) for k,p in pools.items()}
    active = sorted((k for k in FIELDS if depth[k]), key=lambda k:depth[k])
    owner, representative = {}, {}

    def assign(kind, seen):
        for action in pools[kind]:
            family = families[action.chart_id]
            if family in seen:
                continue
            seen.add(family)
            previous = owner.get(family)
            if previous is None or assign(previous, seen):
                representative[kind] = action
                owner[family] = kind
                return True
        return False

    for kind in active:
        assign(kind, set())
    selected = [representative[k] for k in active if k in representative]
    used = {families[a.chart_id] for a in selected}
    counts = Counter(a.kind for a in selected)
    while len(selected) < cap:
        heads = {k: next((a for a in pools[k] if families[a.chart_id] not in used), None) for k in active}
        available = [k for k in active if heads[k] is not None]
        if not available:
            break
        kind = max(available, key=lambda k: Fraction(depth[k], 1+counts[k]))
        action = heads[kind]
        selected.append(action)
        used.add(families[action.chart_id])
        counts[kind] += 1
    return selected


def generate(snapshot, *, reserves=False):
    material = snapshot.context.get('achievement_p2', {})
    matches = all(material.get(k)==getattr(snapshot,k) for k in ('publication','fingerprint','catalog_revision'))
    rows = material.get('rows', {}) if matches else {}
    approved = material.get('approved', {}) if matches else {}
    pools = {k:[] for k in FIELDS}
    counts = {k: dict(candidate=0, admitted=0, selected=0) for k in FIELDS}
    evaluations, families = {}, {}
    for chart in snapshot.charts:
        cid = chart.chart_id
        families[cid] = chart.family
        kind = next_crown(chart.record)
        status = LABELS[kind][0] if kind else '已全良' if is_completed('dondaful_combo', chart.record) else '未观测到完整状态'
        audit = dict(title=chart.title, course=chart.course, current_status=status, next_action=kind,
                     counters={k:_count(chart.record,v) for k,v in FIELDS.items()}, confidence=None,
                     personal_capability=None, remaining_gap=None, difficulty_fit=None, action_specific_evidence=None,
                     exclusion=None, admitted=False, selected=False)
        evaluations[cid] = audit
        if not kind:
            audit['exclusion'] = 'already_dondaful' if is_completed('dondaful_combo',chart.record) else 'unknown_state'
            continue
        counts[kind]['candidate'] += 1
        entry = rows.get(cid, {})
        if entry.get('kind') != kind:
            entry = {}
        core = entry.get('core') or {}
        audit.update({k:entry.get(k) for k in ('personal_capability','remaining_gap','difficulty_fit','action_specific_evidence')})
        b4 = _verified_attempts(snapshot,chart,kind)
        if kind=='clear':
            core=_clear_observation(snapshot,chart) or {}
            if not core:
                b4={}
        if b4 or (kind=='clear' and core):
            audit.update(_attempt_observation(chart,kind))
        if not b4 and not core:
            audit['exclusion'] = entry.get('exclusion') or 'bound_action_evidence_unavailable'
            continue
        action = _action(snapshot,chart,kind,core,b4,approved.get(cid))
        ready = b4.get('actionability',{}).get('readiness')
        rank = ({'ready_now':0,'reasonable_stretch':1}.get(ready,2), -core.get('index',0),
                core.get('primary',0),core.get('secondary',0),cid)
        pools[kind].append((rank,action))
        audit.update(admitted=True, confidence=action.evidence.confidence, core=plain(core), readiness=ready)
        counts[kind]['admitted'] += 1
    ordered = {}
    for kind, entries in pools.items():
        ordered[kind] = [action for _,action in sorted(entries,key=lambda r:r[0])]
        for rank, action in enumerate(ordered[kind],1):
            evaluations[action.chart_id]['within_type_rank'] = rank
    selected = _choose(ordered, families)
    for action in selected:
        evaluations[action.chart_id]['selected'] = True
        counts[action.kind]['selected'] += 1
    former = []
    for cid,g in approved.items():
        a = evaluations.get(cid, {})
        eligible = a.get('admitted',False) and a.get('next_action')==g['kind']
        former.append(dict(chart_id=cid,title=a.get('title'),kind=g['kind'],round_one='ACCEPT',
                           eligible=eligible, selected=eligible and a['selected'],
                           exclusion=None if eligible else a.get('exclusion') or 'prior_action_no_longer_current'))
    admitted_types = [k for k in FIELDS if counts[k]['admitted']]
    selected_types = [k for k in FIELDS if counts[k]['selected']]
    reason = ('无通过资格检查的目标。' if not admitted_types else
              '仅一种目标通过资格检查。' if len(admitted_types)==1 else
              '不同目标的合格曲目属于同一歌曲家族。' if len(selected_types)==1 else
              '各目标先独立准入排序，再按不同歌曲家族和合格池深度组合。')
    candidates = list(selected)
    if reserves:
        used = {families[a.chart_id] for a in selected}
        remaining = {k: [a for a in actions if families[a.chart_id] not in used]
                     for k, actions in ordered.items()}
        candidates.extend(_choose(remaining, families))
    return ModuleResult('crown',tuple(candidates),dict(pools=counts, evaluations=evaluations,
        accepted_pool=former, accepted_reserves=[r for r in former if r['eligible'] and not r['selected']],
        composition_reason=reason, shortfall=QUOTAS['crown']-len(selected)))
