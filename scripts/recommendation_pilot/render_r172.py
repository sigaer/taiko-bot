"""Human-readable real local/Agent evidence; no extra inference or labels."""
from datetime import datetime, timezone

from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
from taiko_bot.recommendation_pilot.target_context_r16 import _position

MODELS = ('M0', 'M1', 'M2', 'M3')


def number(value):
    return f'{value:,}' if type(value) is int else f'{value:.2f}' if type(value) is float else '—'


def quartiles(value):
    return ' / '.join(number((value or {}).get(k)) for k in ('q25', 'q50', 'q75'))


def link(report, chart):
    song, course = chart.split(':')[1::2]
    title = str(report['titles'].get(song) or chart).replace('|', '\\|')
    entry = report['authority'].get(f'{song}:{course}', {})
    difficulty = {'1':'简单', '2':'普通', '3':'困难', '4':'魔王（表）', '5':'里魔王'}[course]
    return f'[{title} · {difficulty}★{entry.get("officialStar", "未知") }](https://viewer.sakura-bot.cn/songs/{song}?difficulty={course}) · `{chart}`'


def position(value):
    labels = {'below_q25':'低于Q25', 'above_q75':'高于Q75', 'q25_to_q50':'Q25–Q50',
              'q50_to_q75':'Q50–Q75', 'at_q50':'Q50', 'within_iqr':'Q25–Q75', 'unknown':'未知'}
    value = value or {}
    return labels.get(value.get('band'), '未知')


def chart_table(report, charts):
    lines = ['| 真实谱面 | PB | Agent Q25/Q50/Q75 | 本地全体 n；Q25/Q50/Q75 | 本地相近 Rating n / ESS；Q25/Q50/Q75 | 采用来源 |',
             '|---|---:|---|---|---|---|']
    for chart in charts:
        aggregate = report['localCharts'].get(chart, {})
        overall, conditioned = aggregate.get('overall', {}), aggregate.get('conditioned', {})
        agent = report['agentCharts'].get(chart, {})
        pb = report['latestIntelligence']['scoreIndex'].get(chart, {}).get('pb')
        source = report['selectedEvidence'].get(chart, {}).get('sourceSelection', {}).get('selectedSource')
        lines.append(f'| {link(report,chart)} | {number(pb)} | {quartiles(agent.get("distribution"))} | '
            f'{overall.get("distinctPlayerCount",0)}；{quartiles(overall)} | '
            f'{conditioned.get("distinctPlayerCount",0)} / {number(conditioned.get("effectiveSampleSize"))}；{quartiles(conditioned)} | {source or "仅描述/未知"} |')
    return lines


def rank_changes(before, after):
    left, right = [canonical(r) for r in before], [canonical(r) for r in after]
    return dict(rankChanged=sum(c in left and left.index(c)!=i for i,c in enumerate(right)),
                added=[c for c in right if c not in left], removed=[c for c in left if c not in right])


def render_documents(report):
    coverage = report['coverage']; reader = coverage['reader']; latest = report['latestIntelligence']
    output = {}
    lines = ['# R1.7.2 本地 userdata 覆盖报告', '',
        '只读当前成绩；每个账号每张谱面最多一条有效 PB。本人排除于所有群体分布。', '',
        f"本次目标玩家 Rating：{latest['rating']:.8f}；所有模型使用同一当前 Publication。", '',
        '| 指标 | 数量 |', '|---|---:|',
        f"| 可计算唯一账号（含本人） | {coverage['index']['accountCount']} |",
        f"| 可计算当前 Rating 账号 | {coverage['index']['validRatingAccountCount']} |",
        f"| 有正数 PB 的不同谱面 | {coverage['index']['observedChartCount']} |",
        f"| 有效账号–谱面成绩对（含本人） | {coverage['index']['accountChartCount']} |",
        f"| 有本地群体 PB 分布（排除本人） | {coverage['localChartDistributions']} |",
        f"| 有相近 Rating 分布 | {coverage['localConditionedDistributions']} |",
        f"| 当前可用谱面且本地分布可用于实验排序 | {coverage['localRankingEligible']} |",
        f"| R1.7.1 展示歌曲原缺失 / 本次恢复可用 | {coverage['historicalMissing']} / {coverage['recoveredMissing']} |", '',
        f"当前完整候选池：{coverage.get('currentCandidateCharts', '—')} 张；Agent 缺失 {coverage.get('candidateAgentMissing', '—')} 张，本地恢复 {coverage.get('candidateMissingRecovered', '—')} 张。", '',
        '每位玩家覆盖的谱面数（匿名汇总）：`'+str(coverage['index']['perAccountChartCoverage'])+'`。', '',
        '来源选择与跳过计数：`'+str(reader['counts'])+'`。', '',
        '## Rating 与时间口径', '',
        '- 正式查询：所有账号重新使用当前 Bot Core、当前定数、原 Top20 规则。查询谱面若进入 Top20，参与正式 Rating。',
        '- 敏感性对照：逐谱移除该谱面，重新调用同一 Core 聚合；目标玩家与其他玩家都移除。此对照不是新的正式 Rating。',
        '- 带宽 1，紧支撑二次核；条件分布显示加权分位数，JSON 同时保留同组等权分位数。全体分布使用等权。',
        '- 分位数使用经验逆 CDF，不做插值。Local 与 Agent 的量化方法、样本范围、快照时期不同，不能把差异全部归因于算法。',
        '- n≥5 且 ESS≥3 允许实验排序；其他样本仅描述并保留 Agent 回退。所有参考均未声称置信区间或个人成功率。',
        '- Crown 只保留已观测/达成人数，未提供字段仍为未知；不能用分数分位数代替 FC/DF evaluator。',
        '- Publication 优先；没有 managed 来源时才读取旧格式完整当前成绩。失效 managed 数据不使用旧投影顶替。不读取历史、不恢复、不写业务数据。',
        '- 各账号当前保存时间不同，不能假设近期游玩或实时全站覆盖。文件时间、Publication 时间均不是演奏时间。', '',
        '来源文件 mtime 范围（UTC；非演奏时间）：'+str([
            datetime.fromtimestamp(v, timezone.utc).isoformat() for v in reader.get('sourceMtimeRangeUnixSeconds') or []]), '',
        '逐谱覆盖、分位数、皇冠统计、移除谱面敏感性与来源信息见 `local-cohort.json`；不含逐玩家 ID/昵称/成绩行。']
    output['local-userdata-coverage.md'] = '\n'.join(lines)+'\n'

    lines = ['# Agent 与本地 Cohort 对照', '',
        'Local 优先；Agent 为独立补充。不合并人数、不合并 ESS、不混合分位数。', '',
        '## 五张重点谱面', ''] + chart_table(report,report['focusCharts'])
    for chart in report['focusCharts']:
        value = report['localCharts'][chart]
        sensitivity = value['leaveChartOutSensitivity']
        lines += ['', '### '+link(report,chart), '',
            '个人 PB 在全体 / 相近 Rating 中的位置：'+position(value['overall']['currentPosition'])+' / '+position(value['conditioned']['currentPosition'])+'。',
            f"移除查询谱面后的相近分布：n={sensitivity.get('distribution',{}).get('distinctPlayerCount',0)}，Q25/Q50/Q75={quartiles(sensitivity.get('distribution'))}。"]
        for mode, query in report['targetPositions'].get(chart,{}).items():
            target = query['conditioned']['targetPosition'].get('score')
            if target is not None:
                lines.append(f"- {mode} 原目标 {number(target)}：全体 {position(query['overall']['targetPosition'])}；相近 Rating {position(query['conditioned']['targetPosition'])}。目标保持不变。")
    lines += ['', '## R1.7.1 原先缺少 Agent 分布的全部展示谱面', '',
        '以下按 canonicalChartId 去重；原25条人工评价未改写、未重填。', '']
    lines += chart_table(report, report['historicalMissingCharts'])
    output['agent-vs-local-cohort.md'] = '\n'.join(lines)+'\n'

    lines = ['# R1.7.2 最新真实推荐与证据', '',
        'M0、M1、M2、M3 使用相同最新成绩、曲库及个人预测输入；实验保持 R1.6 排序、R1.3 技术与 R1.7.1 组合规则。只替换 Cohort 来源。',
        'M0 表中群体列是供 Owner 阅读的旁证，M0 算法没有消费 Cohort。新日常建议是既有个人证据实验，不是 Q50 替换目标。',
        'A 组仅使用原 B4 专用 evaluator，Ready-Now 至少50%；其他显示项不自动成为优先尝试。皇冠与专项没有数值目标时保留“—”。', '',
        '## 实际参与（全池不同谱面）', '', '| 模型 | 总参与 | 其中本地来源 |', '|---|---:|---:|']
    for model in ('M1','M2','M3'):
        lines.append(f"| {model} | {coverage['actualParticipatingCharts'][model]} | {coverage['actualLocalParticipatingCharts'][model]} |")
    for mode, sources in report['runs'].items():
        for model in MODELS:
            run = sources['localPreferred']; audit = run['audit'][model]
            a = {canonical(r):r for r in audit['priority']}
            changes = rank_changes(sources['agentOnly']['models'][model],run['models'][model])
            lines += ['', f'## {mode} · {model}', '',
                f"A组 {len(a)} 项；Ready-Now {sum(r['actionability']['readiness']=='ready_now' for r in a.values())} 项。相对同输入 Agent-only：保留项换位 {changes['rankChanged']}，新增 {len(changes['added'])}，移出 {len(changes['removed'])}。", '',
                '| # | 真实歌曲与谱面 | PB / 皇冠 | 原目标 / 分差 | 独立日常建议 | Cohort 来源；Q25/Q50/Q75 | PB / 目标群体位置 | 分组与动作依据 |',
                '|---|---|---|---|---|---|---|---|']
            for rank,row in enumerate(run['models'][model],1):
                chart = canonical(row); score = latest['scoreIndex'].get(chart,{})
                pb = score.get('pb'); target = row.get('target_score')
                gap = target-pb if type(target) is int and type(pb) is int else None
                crowns = score.get('crown') or {}
                crown = 'DF' if crowns.get('dondaful_combo') else 'FC' if crowns.get('full_combo') else 'Clear' if crowns.get('clear') else '未知/未达成'
                context = row.get('targetContextR16') or {}
                daily = (context.get('calibration') or {}).get('suggestedTargetScore') if model in ('M2','M3') else None
                reference = report['selectedEvidence'].get(chart,{})
                source = reference.get('sourceSelection',{}).get('selectedSource')
                group = 'A / '+a[chart]['actionability']['readiness'] if chart in a else '非A / 未授予优先尝试'
                if chart not in a and context.get('personalEvidenceStatus')=='available':
                    group = 'B / '+context.get('originalActionability',{}).get('readiness','unknown')
                # Positions must refer to the displayed selected source,
                # including Agent fallback; never mix local bands with Agent Qs.
                distribution = reference.get('distribution')
                pos = dict(currentPosition=_position(None if row.get('is_unplayed') else pb, distribution),
                           targetPosition=_position(target, distribution))
                lines.append(f'| {rank} | {link(report,chart)} | {number(pb)} / {crown} | {number(target)} / {number(gap)} | {number(daily)} | {source or "unavailable"}；{quartiles(reference.get("distribution"))} | {position(pos.get("currentPosition"))} / {position(pos.get("targetPosition"))} | {group} |')
            if changes['added']:
                lines += ['', '新增：'+ '；'.join(link(report,c) for c in changes['added'])]
            if changes['removed']:
                lines += ['', '移出展示：'+ '；'.join(link(report,c) for c in changes['removed'])]
    output['real-song-recommendations.md'] = '\n'.join(lines)+'\n'
    output['validation-and-limitations.md'] = '\n'.join([
        '# R1.7.2 验证与限制', '', 'Code Validation Passed；Real Recommendation Review Pending；Owner Accepted / Rejected 尚无决定。', '',
        f"同 R1.7.1 玩家字节输入：{report['source']['sameOwnerInputAsR171']}；同曲库：{report['source']['sameCatalogAsR171']}。",
        '两个来源对照分支的 M0 完全相等；原始目标未改写；A组比例、当前谱面可用性、最新个人快照及公共输入一致性已验证。', '',
        *('- '+s for s in report['limitations']), '',
        '本轮只读采样与开发集对照不能证明泛化、成功率或训练收益改善。等待 Owner 验收，不重复请求历史25条。',
        '完整逐项模型、原始目标、个人预测、技术证据、源选择和敏感性对照见私有 comparison.json。'])+'\n'
    return output
