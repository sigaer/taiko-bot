"""Stable PB from the full played pool and frozen R1.9.1 decision ledger."""
from datetime import datetime, timedelta

from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from taiko_bot.recommendation_pilot.ranking_r19 import rank

from .contracts import EvidenceBundle, ModuleResult, RecommendationAction, RecommendationLifecycle, plain


def _current_action(chart, slot, as_of):
    target = slot.get('executableTarget')
    original = slot.get('action') or {}
    if not original or type(target) is not int or original.get('targetScore') != target:
        return None
    action = plain(original['action'])
    if (action.get('canonicalChartId') != chart.chart_id or action.get('target_score') != target
            or action.get('targetHash') != target_hash(action)):
        return None
    v1 = chart.evidence['prediction'].get('V1', {})
    evidence = v1.get('evidence') or {}
    ceiling = chart.evidence['row']['scoreCeiling']
    if (type(ceiling) is not int or not chart.current_pb < target <= ceiling or
            evidence.get('estimate', {}).get('currentBestScore') != chart.current_pb):
        return None
    checked = evaluate(action, plain(evidence), as_of=as_of)
    if checked['readiness'] not in ('ready_now', 'reasonable_stretch'):
        return None
    return dict(action=action, actionability=checked, targetScore=target)


def _recommend(chart, ranked, stable, challenge):
    d = chart.evidence['decision']
    model_values = {}
    for name in ('V1', 'V2'):
        prediction = chart.evidence['prediction'].get(name, {})
        quality = d['quality'].get(name, {})
        model_values[name] = dict(pb=prediction.get('predictedPB'),
            stable=prediction.get('stableScoreEstimate'), interval=quality.get('interval'),
            residual=quality.get('medianAbsoluteNormalizedError'), support=quality.get('status'))
    confidence = d['confidence']
    comparison = {'Agreement': '两套预测的误差区间相交', 'Divergence': '两套预测的误差区间有分歧',
                  'V1 Only': '仅 V1 有个人校准区间', 'V2 Only': '仅 V2 有个人校准区间'}.get(
                      d['agreement']['state'], '个人预测区间有限')
    cohort = d['cohort']
    position = {'below_q25': '低于下四分位', 'q25_to_q50': '在下四分位与中位数之间',
                'at_q50': '位于中位数', 'q50_to_q75': '在中位数与上四分位之间',
                'above_q75': '高于上四分位', 'unknown': '缺少可比分布'}
    summary = f"{comparison}，目标{position[cohort['positions']['stable']]}"
    reason = f"个人稳定估计支持比当前 PB 提升 {stable['targetScore'] - chart.current_pb:,} 分。"
    lowered = (d.get('targets') or {}).get('stable', {}).get('beforePeerDifficulty')
    if lowered:
        reason = f"同水平玩家在这张谱普遍偏低，目标已下调，比当前 PB 提升 {stable['targetScore'] - chart.current_pb:,} 分。"
    b4 = dict(familyId=chart.family, song_id=ranked['song_id'], action=stable['action'],
              actionability=stable['actionability'])
    details = dict(models=model_values, cohort=cohort, cohortSource=chart.evidence['row']['cohort'].get('source'),
                   rhythm=d['personalRhythm']['status'], scoreCeiling=chart.evidence['row']['scoreCeiling'],
                   b4ValidUntil=(datetime.fromisoformat(chart.evidence['prediction']['V1']['evidence']['prediction']['featureCutoff'])
                                 + timedelta(days=30)).isoformat(),
                   referenceRollIPS=20, stableSource=ranked['sourceModel'],
                   challengeB4=challenge['actionability'] if challenge else None)
    if d.get('peerDifficulty'):
        details['peerDifficulty'] = dict(d['peerDifficulty'], before=lowered)
    # Bind the selected model only when this very target came from the decision.
    # An owner-retained goal may have been revalidated without a new model selection.
    decision = (d.get('targets') or {}).get('pb_challenge') or {}
    if (challenge and ranked['sourceModel'] in model_values
            and decision.get('executableTarget') == challenge['targetScore']):
        details['challengeModel'] = decision.get('sourceModel')
    return RecommendationAction('pb', chart.chart_id, 'stable_pb', f'当前 PB {chart.current_pb:,}',
        f"稳定达到 {stable['targetScore']:,} 分", reason, EvidenceBundle(confidence, summary, details, b4),
        RecommendationLifecycle('high_score', stable['targetScore']), target=stable['targetScore'],
        challenge=challenge['targetScore'] if challenge else None)


def generate(snapshot):
    """Rank supported stable scores; retain separately supported challenge-only goals in the audit."""
    as_of = datetime.fromisoformat(snapshot.as_of)
    rows, decisions, eligible = [], {}, {}
    challenge_only = {}
    for chart in snapshot.charts:
        row = chart.evidence.get('row') or {}
        decision = chart.evidence.get('decision') or {}
        if (row.get('canonicalChartId') != chart.chart_id or row.get('currentPB') != chart.current_pb
                or decision.get('confidence') not in ('High', 'Medium') or not chart.evidence.get('prediction')):
            continue
        targets = decision['targets']
        stable = _current_action(chart, targets['stable'], as_of)
        challenge = _current_action(chart, targets['pb_challenge'], as_of)
        if not stable:
            if challenge:
                challenge_only[chart.chart_id] = challenge['targetScore']
            continue
        if challenge and challenge['targetScore'] <= stable['targetScore']:
            challenge = None
        eligible[chart.chart_id] = (chart, stable, challenge)
        # Legacy rank consumes mutable B4 rows. Only copy the small ranking view.
        view = {k: decision[k] for k in ('quality', 'confidence', 'agreement', 'personalRhythm', 'cohort')}
        view['targets'] = {'stable': dict(targets['stable'], action=stable)}
        decisions[chart.chart_id] = {'R1.9.1': view}
        rows.append(row)
    ranked = rank(rows, decisions, 'R1.9.1', 'stable', limit=len(rows))
    candidates = []
    for item in ranked:
        chart, stable, challenge = eligible[item['canonicalChartId']]
        candidates.append(_recommend(chart, item, stable, challenge))
    return ModuleResult('pb', tuple(candidates), dict(playedCharts=sum(c.current_pb is not None for c in snapshot.charts),
        stableSupported=len(eligible), rankedFamilies=len(candidates), challenge_only=challenge_only))
