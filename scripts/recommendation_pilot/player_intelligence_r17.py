"""Current official Core intelligence for private, frozen-input comparisons."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re
from zoneinfo import ZoneInfo

try:
    from .snapshot_r17 import _digest,_index,_integer,_chart,SOURCE_COUNTERS,CROWN_COUNTERS
except ImportError:  # Direct invocation from the private replay script directory.
    from snapshot_r17 import _digest,_index,_integer,_chart,SOURCE_COUNTERS,CROWN_COUNTERS


def _goal_chart(goal):
    chart=goal.get('canonicalChartId')
    if isinstance(chart,str) and re.fullmatch(r'song:[1-9][0-9]*:course:[1-5]',chart):
        return chart
    return _chart(goal)


def compute_intelligence(current,meta,*,calculator,rating_path,as_of,goals=()):
    """Reuse current Core/constant selection; export derived fields, not records."""
    from sakura_taiko_core.rating.v1 import aggregate_topN_value,compute_dim_topN_means
    if not isinstance(as_of,datetime) or as_of.tzinfo is None:
        raise ValueError('Timezone-aware as_of required')
    rows=calculator.compute_all_from_userdata_records(current['songs'],rating_path,
                                                     collapse_duplicate_versions=False)
    titles={f'song:{r.song_id}:course:{r.level}':r.song_name for r in rows}
    indexed,diagnostics=_index(current)
    scores={}
    for chart,row in indexed.items():
        counters={key:_integer(row.get(key)) for key in SOURCE_COUNTERS}
        crowns={name:None if counters[key] is None else counters[key]>0 for name,key in CROWN_COUNTERS.items()}
        scores[chart]=dict(songId=int(chart.split(':')[1]),course=int(chart.split(':')[3]),
            title=row.get('song_name') or row.get('title') or titles.get(chart),
            pb=_integer(row.get('high_score')),crown=crowns,sourceCounters=counters,
            maxCombo=_integer(row.get('max_combo')))
    completed=[];seen=set()
    crown_keys={'full_combo':'full_combo','fc':'full_combo','dondaful':'dondaful_combo',
                'dondaful_combo':'dondaful_combo','df':'dondaful_combo','clear':'clear'}
    for goal in goals:
        chart=_goal_chart(goal);kind=goal.get('target_key',goal.get('targetKey'))
        target=_integer(goal.get('target_score',goal.get('targetScore')))
        key=(chart,kind,target)
        if chart is None or key in seen:
            continue
        seen.add(key);score=scores.get(chart)
        crown=crown_keys.get(kind)
        if score is None:
            value=None;reason='current_record_unknown_or_identity_ambiguous'
        elif crown:
            value=score['crown'][crown];reason='current_crown_source_counter'
        elif target is not None and score['pb'] is not None:
            value=score['pb']>=target;reason='current_pb_against_original_numeric_target'
        else:
            value=None;reason='numeric_target_or_pb_unknown'
        completed.append(dict(canonicalChartId=chart,targetKey=kind,targetScore=target,
            completed=value,currentPB=score['pb'] if score else None,evidence=reason))
    return dict(publication=deepcopy(meta['publication']),scoreRevision=meta['scoreSha256'],
        fingerprint=_digest(current),rating=aggregate_topN_value(rows,'AI_rating',20),
        sixDimensions=compute_dim_topN_means(rows,20),ratingSamples=len(rows),
        ratingDefinition='current-official-bot-core-v1-ai-top20',
        ratingConfigSha256=sha256(Path(rating_path).read_bytes()).hexdigest(),
        scoreIndex=scores,goalCompletions=completed,identityDiagnostics=diagnostics,
        computedAt=as_of.isoformat(),sourceFileTimes=deepcopy(meta['fileTimes']),
        sourceSemantics='derived from the authorized Publication PB/crown snapshot; source counters and filesystem observations are not attempts or play sessions')


def _local(value):
    if type(value) not in (int,float):
        return '未知'
    return datetime.fromtimestamp(value,ZoneInfo('Asia/Shanghai')).isoformat()


def _text(value):
    return '未知' if value is None else str(value).replace('|','/').replace('\n',' ')


def render_score_updates(lineageSummary,snapshots,updates):
    """Render actual lineage counts, input intelligence and observed differences.

    ``updates`` are diff_scores dictionaries plus optional ratingDelta,
    sixDimensionDelta, newlyCompletedGoals, affectedCandidates and publication
    labels. The caller computes those deltas using unchanged official Core.
    """
    chain=lineageSummary
    # The caller can enrich this derived index from its already loaded catalog.
    # Prefer the latest supplied title; this renderer never reads another source.
    titles={}
    for snapshot in snapshots:
        for chart,score in snapshot['intelligence'].get('scoreIndex',{}).items():
            if score.get('title'):
                titles[chart]=score['title']
    lines=['# BOT-R1.7 成绩观测更新对照','',
        '用户提及两次更新；下表按实际可验证 Publication 链统计，不把提交、来源计数或成绩快照当作演奏次数。','',
        '| 统计 | 实际数量 / 状态 |','|---|---|']
    for key in ('status','reason','commitCount','newCommitCount','scoreUpdateCount',
                'rawSnapshotChangeCount','sameContentCommitCount','scoreUnchangedCommitCount','distinctScoreSnapshotCount'):
        lines.append(f'| {key} | {_text(chain.get(key))} |')
    lines += ['', '成绩更新数比较完整成绩记录内容；仅排序变化、个人信息变化或相同内容提交不计作新成绩更新。',
        f"统计范围：{_text(chain.get('countScope'))}。",'',
        '## 输入快照与当前正式 Core 重算','',
        '| Publication序号 / commitId | 来源文件观测时间（上海） | 提交文件mtime（上海） | Rating | Rating样本 | 六维 |',
        '|---|---|---|---:|---:|---|']
    for snapshot in snapshots:
        meta,intelligence=snapshot['meta'],snapshot['intelligence']
        dimensions='；'.join(f'{name}={value:.6f}' for name,value in intelligence['sixDimensions'].items())
        lines.append(f"| {meta['publication']['sequence']} / `{meta['publication']['commitId']}` | {_local(meta.get('fileTimes',{}).get('mtime'))} | {_local(meta.get('commitFileTimes',{}).get('mtime'))} | {intelligence['rating']:.8f} | {intelligence['ratingSamples']} | {dimensions} |")
    lines += ['', '来源mtime/ctime与提交文件mtime/ctime是不同的文件系统观测；完整值见JSON，均不能称为游玩时间。','']
    for index,update in enumerate(updates,1):
        lines += [f'## 观测转换 {index}','',f"Rating差：{_text(update.get('ratingDelta'))}",
                  '六维差：'+'；'.join(f'{name}={_text(value)}' for name,value in update.get('sixDimensionDelta',{}).items()),'',
                  '| 歌曲 / 谱面 | PB前 / 后 / 差 | 首次观测 / 移除 | 皇冠变化 | 来源计数变化 |',
                  '|---|---|---|---|---|']
        for change in update.get('changes',[]):
            chart=change['canonicalChartId']
            crowns='；'.join(f"{name}:{_text(values['previous'])}→{_text(values['current'])}"
                for name,values in change['crownChanges'].items() if values['previous']!=values['current']) or '无'
            counters='；'.join(f"{name}:{_text(values['previous'])}→{_text(values['current'])}（差{_text(values['delta'])}）"
                for name,values in change['sourceCounterChanges'].items()) or '无'
            song,course=chart.split(':')[1],chart.split(':')[3]
            lines.append(f"| [{_text(titles.get(chart))} · {chart}](https://viewer.sakura-bot.cn/songs/{song}?difficulty={course}) | {_text(change['previousPB'])} / {_text(change['currentPB'])} / {_text(change['pbDelta'])} | {change['newlyObserved']} / {change['recordRemoved']} | {crowns} | {counters} |")
        lines += ['', '新满足的原目标：']
        newly=update.get('newlyCompletedGoals', [g for g in update.get('completedGoals',[]) if g.get('status')=='newly_met_observed'])
        newly=[goal for goal in newly if goal.get('status')!='met_at_first_observation']
        if not newly: lines.append('无可确认的新目标跨越。')
        for goal in newly:
            chart=goal.get('canonicalChartId')
            lines.append(f"- {_text(titles.get(chart))} · {_text(chart)}：{_text(goal.get('targetKey'))} / {_text(goal.get('targetScore'))}")
        lines += ['', '首次观测已满足原目标（不能证明跨越时间）：']
        first=[goal for goal in update.get('completedGoals',[]) if goal.get('status')=='met_at_first_observation']
        if not first: lines.append('无此类记录。')
        for goal in first:
            chart=goal.get('canonicalChartId')
            lines.append(f"- {_text(titles.get(chart))} · {_text(chart)}：{_text(goal.get('targetKey'))} / {_text(goal.get('targetScore'))}；原快照未观测到可比较成绩，仅确认本次条件已满足。")
        affected=update.get('affectedCandidates',[])
        lines += ['',f'受成绩变化影响的既有候选数：{len(affected)}。完整关联见 JSON。','']
    lines += ['缺失或移除记录不解释为零分、未游玩或能力下降；原目标已满足只说明当前快照条件满足，不提供达成时间或演奏成功率。','']
    return '\n'.join(lines)
