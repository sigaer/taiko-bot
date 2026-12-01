"""Readable personal PB targets; original score-line outputs are not rewritten."""

DIFFICULTY={1:'简单',2:'普通',3:'困难',4:'魔王',5:'里魔王'}


def val(value):
    return '未知' if value is None else f'{value:,}' if type(value) is int else f'{value:.2f}' if type(value) is float else str(value).replace('|','/').replace('\n',' ')


def render_markdown(report):
    lines=['# BOT-R1.7.3 个人 PB 提升推荐','',
        '独立于冲极、金雅；全部使用 R1.7.2 同一真实输入和本地 Cohort。原四模型未修改。',
        '稳定目标与更高 PB 挑战分别展示。Core可靠性和ESS都不是个人成功率；无正向提升或证据不充分时不凑数。',
        'M0 + PB 是新增PB功能的对照基线，不是生产M0的变化。Owner Review Pending。','',
        '## 覆盖','', '| 指标 | 数量 |','|---|---|']
    for k in ('allPlayedPositivePB','pbCandidates','predictionSucceeded','predictionFailed','noPredictedImprovement','cohortEligible'):
        lines.append(f'| {k} | {report["coverage"][k]} |')
    for model,rows in report['models'].items():
        lines+=['',f'## {model} + PB Top {len(rows)}','',
            '| 排名 | 真实谱面 | PB | 稳定估计 / 增量 | PB估计 / 增量 | 本模型目标 | 分组 / 依据 | 可靠性 / 邻居数 | Cohort n / ESS / Q25–Q50–Q75 |',
            '|---|---|---:|---|---|---|---|---|---|']
        for r in rows:
            p=r['prediction'];c=r['cohort'];a=r['selectedAction']
            lines.append(f"| {r['rank']} | [{val(r['title'])} · {DIFFICULTY[r['level']]}★{val(r['star'])}]({r['viewerUrl']}) · `{r['canonicalChartId']}` | {val(r['currentPB'])} | {val(p.get('stableScoreEstimate'))} / {val(p.get('stableGain'))} | {val(p.get('predictedPB'))} / {val(p.get('pbGain'))} | {a['kind']} {val(a['targetScore'])}（+{val(a['gain'])}） | {r['group']} / {a['actionability']['readiness']} | {p['reliability']:.1%} / {p.get('stableNeighborCount')},{p.get('pbNeighborCount')} | {val(c['playerCount'])} / {val(c['effectiveSampleSize'])} / {val(c['q25'])}–{val(c['q50'])}–{val(c['q75'])} |")
        audit=report['audit'][model]
        lines+=['',f"A组 {audit['priorityActions']}，其中 Ready-Now {audit['readyNowActions']}。相对 M0 + PB：新增 {len(audit['added'])}，移出 {len(audit['removed'])}，保留项换位 {audit['rankChanged']}。"]
    lines+=['','## 限制与验收','']+['- '+v for v in report['limitations']]
    return '\n'.join(lines)+'\n'
