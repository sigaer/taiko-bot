"""Pure before/after reporting; changes are observations, not causal estimates."""
from copy import deepcopy
import math
import re


def _number(value):
    return type(value) in (int,float) and math.isfinite(value)


def _chart(row):
    chart=row.get('canonicalChartId')
    if isinstance(chart,str) and re.fullmatch(r'song:[1-9][0-9]*:course:[1-5]',chart):
        return chart
    song,course=row.get('song_id'),row.get('level')
    if type(song) is int and song>0 and type(course) is int and 1<=course<=5:
        return f'song:{song}:course:{course}'
    raise ValueError('Comparison requires canonical candidate identity')


def _indexed(rows):
    result={}
    for rank,row in enumerate(rows,1):
        chart=_chart(row)
        if chart in result:
            raise ValueError('Comparison candidate identity duplicated')
        result[chart]=(rank,row)
    return result


def _goal(row):
    return dict(targetKey=row.get('target_key'),targetScore=row.get('target_score'))


def _met(row,intelligence):
    score=intelligence.get('scoreIndex',{}).get(_chart(row))
    if not score:
        return None
    crown={'full_combo':'full_combo','fc':'full_combo','dondaful':'dondaful_combo',
           'df':'dondaful_combo','dondaful_combo':'dondaful_combo','clear':'clear'}.get(row.get('target_key'))
    if crown:
        value=score.get('crown',{}).get(crown)
        return value if type(value) is bool else None
    pb,target=score.get('pb'),row.get('target_score')
    return pb>=target if _number(pb) and _number(target) else None


def _compare_rows(before,after,previous_intelligence,current_intelligence):
    old,new=_indexed(before),_indexed(after)
    details=[];completions=[]
    for chart in dict.fromkeys([*old,*new]):
        old_rank,old_row=old.get(chart,(None,{}))
        new_rank,new_row=new.get(chart,(None,{}))
        title=new_row.get('title') or old_row.get('title') or current_intelligence.get('scoreIndex',{}).get(chart,{}).get('title')
        if old_rank is None:
            status='added'
        elif new_rank is None:
            status='removed'
        else:
            status='retained'
        target_changed=old_rank is not None and new_rank is not None and _goal(old_row)!=_goal(new_row)
        row=dict(canonicalChartId=chart,title=title,status=status,previousRank=old_rank,currentRank=new_rank,
            rankDelta=old_rank-new_rank if old_rank is not None and new_rank is not None else None,
            previousPB=old_row.get('score'),currentPB=new_row.get('score'),
            previousGoal=_goal(old_row) if old_rank is not None else None,
            currentGoal=_goal(new_row) if new_rank is not None else None,
            targetChanged=target_changed,
            numericTargetDelta=new_row['target_score']-old_row['target_score']
                if target_changed and all(_number(r.get('target_score')) for r in (old_row,new_row)) else None)
        details.append(row)
        if old_rank is not None and _met(old_row,current_intelligence) is True:
            was_met=_met(old_row,previous_intelligence)
            completions.append(dict(canonicalChartId=chart,title=title,originalGoal=_goal(old_row),
                previousCompleted=was_met,currentCompleted=True,
                transition='newly_met_observed' if was_met is False else 'already_met' if was_met is True else 'previous_state_unknown',
                disposition='removed' if new_rank is None else 'retained_with_new_target' if target_changed else 'still_present_same_goal',
                causality='completion_and_display_change_observed_not_a_proven_removal_cause'))
    return dict(previousCount=len(before),currentCount=len(after),
        added=[r['canonicalChartId'] for r in details if r['status']=='added'],
        removed=[r['canonicalChartId'] for r in details if r['status']=='removed'],
        moved=[r['canonicalChartId'] for r in details if r['status']=='retained' and r['rankDelta']!=0],
        targetChanged=[r['canonicalChartId'] for r in details if r['targetChanged']],
        rankChanged=sum(a!=b for a,b in zip(old,new))+abs(len(old)-len(new)),
        rows=details,completedOriginalGoals=completions)


def _capabilities(before,after):
    old,new=before.get('sixDimensions',{}),after.get('sixDimensions',{})
    return dict(previousRating=before.get('rating'),currentRating=after.get('rating'),
        ratingDelta=after['rating']-before['rating'] if all(_number(r.get('rating')) for r in (before,after)) else None,
        sixDimensionDelta={key:new[key]-old[key] if _number(old.get(key)) and _number(new.get(key)) else None
                           for key in sorted(set(old)|set(new))},
        previousRatingSamples=before.get('ratingSamples'),currentRatingSamples=after.get('ratingSamples'))


def _runs(value):
    return {'default':value} if 'models' in value else value


def compare_snapshots(snapshots,baseline_runs,historical_runs,latest_runs):
    """Compare fixed M0 sequentially, and frozen R1.6 with current refreshed runs.

    baseline_runs is one mode→M0-rows mapping per chronological snapshot.
    historical_runs/latest_runs are mode→run_models mappings. No prediction,
    candidate generation, evidence mutation, or source access takes place here.
    """
    if not snapshots or len(snapshots)!=len(baseline_runs):
        raise ValueError('One baseline run required for each snapshot')
    transitions=[]
    for index in range(1,len(snapshots)):
        previous,current=snapshots[index-1],snapshots[index]
        left,right=baseline_runs[index-1],baseline_runs[index]
        if set(left)!=set(right):
            raise ValueError('Adjacent M0 runs must cover the same modes')
        transitions.append(dict(previousPublication=deepcopy(previous['meta']['publication']),
            currentPublication=deepcopy(current['meta']['publication']),
            capabilities=_capabilities(previous['intelligence'],current['intelligence']),
            modes={mode:_compare_rows(left[mode],right[mode],previous['intelligence'],current['intelligence']) for mode in left},
            interpretation='same_M0_algorithm_and_current_catalog_across_score_observations_not_an_outcome_validation'))
    history,current=_runs(historical_runs),_runs(latest_runs)
    comparison={}
    for mode in sorted(set(history)|set(current)):
        if mode not in history or mode not in current:
            comparison[mode]=dict(status='unavailable',reason='comparison_mode_missing')
            continue
        old,new=history[mode]['models'],current[mode]['models']
        comparison[mode]=dict(status='available',models={model:_compare_rows(old[model],new[model],
            snapshots[0]['intelligence'],snapshots[-1]['intelligence']) for model in sorted(old.keys()&new.keys())},
            missingModels=sorted(old.keys()^new.keys()))
    return dict(schema='bot-r1.7-snapshot-comparison/1',
        snapshots=[dict(publication=deepcopy(s['meta']['publication']),scoreRevision=s['meta']['scoreSha256']) for s in snapshots],
        capabilityChange=_capabilities(snapshots[0]['intelligence'],snapshots[-1]['intelligence']),
        m0Transitions=transitions,historicalToLatest=comparison,
        historicalComparisonSemantics='frozen_R16_to_current_includes_score_snapshot_and_evidence_refresh_not_pure_score_causality',
        limitations=['Rank and target changes do not prove improved acceptance, success or training outcomes.',
                    'Observed completion and disappearance do not by themselves prove the removal cause.',
                    'Unknown PB/crown state is never replaced by zero or non-completion.'])


def _text(value):
    return '—' if value is None else str(value).replace('|','/').replace('\n',' ')


def _link(row):
    chart=row['canonicalChartId'];_,song,_,course=chart.split(':')
    return f"[{_text(row.get('title'))} · {chart}](https://viewer.sakura-bot.cn/songs/{song}?difficulty={course})"


def _table(lines,comparison):
    lines += ['| 歌曲 / 谱面 | 旧 / 新排名 | 展示变化 | 原 / 新目标 |','|---|---|---|---|']
    for row in comparison['rows']:
        if row['status']=='retained' and row['rankDelta']==0 and not row['targetChanged']:
            continue
        old=row['previousGoal'] or {};new=row['currentGoal'] or {}
        old_goal=old.get('targetScore') if old.get('targetScore') is not None else old.get('targetKey')
        new_goal=new.get('targetScore') if new.get('targetScore') is not None else new.get('targetKey')
        lines.append(f"| {_link(row)} | {_text(row['previousRank'])} / {_text(row['currentRank'])} | {row['status']} | {_text(old_goal)} / {_text(new_goal)} |")
    lines += ['', '已满足的原目标与展示状态：']
    if not comparison['completedOriginalGoals']:
        lines.append('无可确认记录。')
    for row in comparison['completedOriginalGoals']:
        lines.append(f"- {_link(row)}：{row['transition']}；{row['disposition']}。")
    lines.append('')


def render_before_after(result):
    cap=result['capabilityChange']
    lines=['# BOT-R1.7 推荐更新前后对照','',
        '逐次 M0 对照保持相同算法和当前曲库。历史冻结 R1.6 与当前实验对照同时包含成绩与证据刷新，不能把全部差异归因于成绩变化。','',
        f"Rating：{_text(cap['previousRating'])} → {_text(cap['currentRating'])}；差 {_text(cap['ratingDelta'])}。",
        '六维差：'+'；'.join(f'{k}={_text(v)}' for k,v in cap['sixDimensionDelta'].items()),'']
    for step in result['m0Transitions']:
        lines += [f"## 相同 M0：Publication {step['previousPublication']['sequence']} → {step['currentPublication']['sequence']}",'']
        for mode,comparison in step['modes'].items():
            lines += [f"### {mode}：新增{len(comparison['added'])} / 移出{len(comparison['removed'])} / 目标变化{len(comparison['targetChanged'])}",'']
            _table(lines,comparison)
    lines += ['## 冻结 R1.6 → 当前成绩及刷新证据','']
    for mode,entry in result['historicalToLatest'].items():
        if entry['status']!='available':
            lines += [f"{mode}：unavailable（{entry['reason']}）。",'']
            continue
        for model,comparison in entry['models'].items():
            lines += [f"### {mode} · {model}：新增{len(comparison['added'])} / 移出{len(comparison['removed'])} / 目标变化{len(comparison['targetChanged'])}",'']
            _table(lines,comparison)
    lines += ['完成原目标与候选消失是并列观测；不代表已经证明排除因果，也不代表推荐质量、成功率或训练收益改善。','']
    return '\n'.join(lines)


def compare_predictions(historical_runs,latest_personal_by_mode):
    """Compare displayed historical personal estimates with current Core output.

    An undisplayed old estimate is unknown, even if another historical pool
    might contain one. Prediction score changes are never actual PB changes.
    """
    history=_runs(historical_runs);changes=[]
    for mode,contexts in latest_personal_by_mode.items():
        displayed=history.get(mode,{}).get('models',{}).get('M2',[])
        old_rows={_chart(row):row for row in displayed}
        for chart,context in contexts.items():
            old=old_rows.get(chart,{})
            prior=old.get('targetContextR16',{})
            evidence=context.get('evidence',{})
            estimate=evidence.get('estimate',{})
            prediction=evidence.get('prediction',{})
            old_stable,old_pb=prior.get('stableScore'),prior.get('predictedPB')
            stable,pb=estimate.get('stableScore'),estimate.get('pbScore')
            # Only provenance actually retained with the displayed row counts.
            old_action=old.get('action',{})
            old_prediction=old.get('personalEvidenceR16',{}).get('prediction',{})
            changes.append(dict(mode=mode,canonicalChartId=chart,title=old.get('title'),
                previousStableScore=old_stable,currentStableScore=stable,
                stableEstimateDelta=stable-old_stable if _number(stable) and _number(old_stable) else None,
                previousPredictedPB=old_pb,currentPredictedPB=pb,
                pbEstimateDelta=pb-old_pb if _number(pb) and _number(old_pb) else None,
                previousPersonalAssessment=prior.get('personalAssessment','unknown'),
                previousScoreRevision=old_action.get('scoreRevision'),
                currentScoreRevision=prediction.get('scoreRevision') or evidence.get('scope',{}).get('scoreRevision'),
                previousTargetIdentityExcluded=old_prediction.get('targetIdentityExcluded'),
                currentTargetIdentityExcluded=prediction.get('targetIdentityExcluded'),
                previousEvidenceStatus='displayed_personal_estimate' if _number(old_stable) or _number(old_pb) else 'unknown',
                semantics='personal_model_estimate_change_not_observed_pb_change_or_success_probability'))
    return changes


def render_prediction_changes(changes):
    lines=['# BOT-R1.7 个人预测刷新对照','',
        '以下是 Core 个人模型的稳定分数与 PB 估计变化，不是实际 PB 变化。旧证据仅取历史 M2 已展示项，缺少旧估计保持未知。','',
        '| 模式 / 谱面 | 稳定分估计：旧 / 新 / 差 | PB估计：旧 / 新 / 差 | 当前目标身份已排除 |',
        '|---|---|---|---|']
    for row in changes:
        lines.append(f"| {_text(row['mode'])} / {_link(row)} | {_text(row['previousStableScore'])} / {_text(row['currentStableScore'])} / {_text(row['stableEstimateDelta'])} | {_text(row['previousPredictedPB'])} / {_text(row['currentPredictedPB'])} / {_text(row['pbEstimateDelta'])} | {_text(row['currentTargetIdentityExcluded'])} |")
    lines += ['', '双方成绩 Revision 和目标身份排除证据保留在 JSON；历史显示未保留的来源字段保持未知，不从曲库或 Cohort 推造。','']
    return '\n'.join(lines)
