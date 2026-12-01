"""Private real-song review, with observations and inferences kept explicit."""
def score(value):
    return f'{value:,}' if type(value) is int else 'Unknown'


def write_review(report,out):
    comparison=['# M0–R1.8 PB 对照','',
        '旧 M0/M1/M2/M3 + PB 使用原 R1.7.3 报告，算法、目标和排名未覆盖。生产 M0 与此处 M0 + PB 是不同入口。',
        '所有 R1.8 组合共享冻结成绩与谱面计分元数据。V2 使用独立技术特征与 train-only 近邻分位估计，不平均两模型。V2 stable 是跨谱面 PB 的保守代理，不是重复试打稳定分布。','',
        '|组合|High|Medium|Low|稳定执行候选|挑战执行候选|稳定Top20|挑战Top20|',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name,audit in report['fusion']['audit'].items():
        counts=audit['confidence'];m=report['fusion']['models'][name]
        comparison.append('|'+name+'|'+'|'.join(str(v) for v in (counts.get('High',0),counts.get('Medium',0),counts.get('Low',0),
            audit['executable']['stable'],audit['executable']['pb_challenge'],len(m['stable']),len(m['pb_challenge'])))+'|')
    comparison += ['', '候选覆盖：'+str(report['coverage']['crossValidation']),
        '当前计分参考：'+str(report.get('scoringReference',{})),
        '个人残差匹配规则：'+str(report['personalRhythmProfile']['controls']),
        'V2 独立歌曲族留出：'+str({k:v for k,v in report['independentHoldout'].items() if k!='rows'}),
        'V1 是按20秒速重算的 leave-target-out 对照，训练集合与 V2 不同；不据此声称泛化改善。']
    comparison+=['','|冻结基线|Full目标类型|新增|移出|保留换位|','|---|---|---:|---:|---:|']
    for model,kinds in report['baselineComparison'].items():
        for kind,d in kinds.items():comparison.append(f"|{model} + PB|{kind}|{len(d['added'])}|{len(d['removed'])}|{d['retainedRankChanged']}|")
    comparison+=['','## 逐组合 Top20','']
    for name,kinds in report['fusion']['models'].items():
        for kind,rows in kinds.items():
            comparison += [f'### {name} / {kind}','','|排名|歌曲|真实PB|目标|证据|群体位置|','|---:|---|---:|---:|---|---|']
            for r in rows:comparison.append(f"|{r['rank']}|[{r['title']}]({r['viewerUrl']})|{r['currentPB']}|{r['selectedAction']['targetScore']}|{r['confidence']}|{r['targetPosition']}|")
            if not rows:comparison.append('|—|没有满足门控的可执行目标|—|—|—|—|')
            comparison.append('')
    (out/'model-comparison.md').write_text('\n'.join(comparison)+'\n')
    lines=['# R1.8 真实歌曲 Owner Review','',
        '状态：待 Owner 验收。此处没有新试打结果；PB 是冻结观察，模型目标、群体统计和 TJA 结构分列。',
        'V2：'+report['source']['v2']['status']+'。V2 使用独立个人近邻 PB 估计；缺失输出不构成模型一致。','',
        '|歌曲 / Chart ID|实际 PB|V1 stable / PB|V2 stable proxy / PB|模型状态|Q25 / Q50 / Q75|Full 证据等级|稳定 / 挑战执行目标|',
        '|---|---:|---|---|---|---|---|---|']
    cross={c['canonicalChartId']:c for c in report['crossValidation']['rows']}
    for chart,case in report['ownerReview'].items():
        row=case.get('row') or {};p=row.get('prediction',{});c=row.get('cohort',{})
        decision=(case.get('decisions') or {}).get('Full Model',{});targets=decision.get('targets',{})
        v2=cross.get(chart,{}).get('models',{}).get('V2',{})
        title=row.get('title',chart).replace('|','\\|')
        lines.append(f"|[{title}]({row.get('viewerUrl','')}) / {chart}|{score(row.get('currentPB'))}|{score(p.get('stableScoreEstimate'))} / {score(p.get('predictedPB'))}|"+
            f"{score(v2.get('stableScoreEstimate'))} / {score(v2.get('predictedPB'))}|{cross.get(chart,{}).get('state','unknown')}|"+
            ' / '.join(score(c.get(k)) for k in ('q25','q50','q75'))+'|'+decision.get('confidence','Unknown')+'|'+
            ' / '.join(score(targets.get(k,{}).get('executableTarget')) for k in ('stable','pb_challenge'))+'|')
    for chart,case in report['ownerReview'].items():
        row=case.get('row') or {};rhythm=case.get('rhythm') or {};d=(case.get('decisions') or {}).get('Full Model',{})
        lines+=['',f"## {row.get('title',chart)} · {chart}",'',
            '技术结构证据：'+str(rhythm.get('summary',rhythm.get('reason','Unknown'))),
            '个人节奏匹配：'+str(d.get('personalFit',{})),
            '决策理由：'+str(d.get('reasonCodes',[])),
            '动作限制：'+str({k:v['reasons'] for k,v in d.get('targets',{}).items()}),
            'Owner：合理 / 太高 / 太低 / 暂不尝试：________；依据或真实试打结果：________。',
            '未验证推断：结构困难不自动意味着个人短板；没有独立样本不作专项结论。']
    (out/'owner-review.md').write_text('\n'.join(lines)+'\n')
    chart='song:1096:course:5';case=report['ownerReview'][chart];r=report['rhythm'].get(chart,{})
    owner=case.get('row') or {};prediction=owner.get('prediction',{});decision=(case.get('decisions') or {}).get('Full Model',{})
    lines=['# NEKOKUJIRA Ura Oni — R1.8 局部结构','',
        'Canonical Chart ID：`'+chart+'`。时间零点是 #START；audioSeconds = seconds − OFFSET。',
        '节奏型来自相邻真实音符拍距。连续段端点可共用，不可把各段音符数相加。',
        '源哈希：`'+str(r.get('sourceHash'))+'`；状态：'+r.get('status','unknown')+'。',
        '个人预测修正体现在独立 V2 对照、证据门控与动作抑制；未拟合节奏残差校正分数。',
        f"冻结真实 PB：{score(owner.get('currentPB'))}；V1 stable / PB：{score(prediction.get('stableScoreEstimate'))} / {score(prediction.get('predictedPB'))}。",
        'V2 stable proxy / PB：'+str({k:cross[chart]['models']['V2'].get(k) for k in ('stableScoreEstimate','predictedPB','stableNeighborCount','reliability','reasonCodes')})+'；模型状态：'+cross[chart]['state'],
        '群体参考：'+str(owner.get('cohort',{})),
        '技术结构汇总：'+str(r.get('summary',{})),
        'R1.8 目标决策：'+str({k:{f:v[f] for f in ('rawTarget','executableTarget','reasons')} for k,v in decision.get('targets',{}).items()}),
        '个人节奏关联：'+str(decision.get('personalFit',{})),
        '完整 events / measures / timingCommands / repeatedStructures 见私有 comparison.json。','',
        '|节奏型|连续音符数|小节|起始秒|结束秒|起始 BPM|结束 BPM|','|---|---:|---|---:|---:|---:|---:|']
    for s in r.get('segments',[]):
        lines.append(f"|{s['subdivision']}|{s['noteCount']}|{','.join(map(str,s['measures']))}|{s['start']['seconds']:.6f}|{s['end']['seconds']:.6f}|{s['start']['bpm']}|{s['end']['bpm']}|")
    lines+=['','## 全部混合段','','|小节|音符数|间隔节奏序列|转换次数|局部熵 bits|','|---|---:|---|---:|---:|']
    for m in r.get('mixedPatterns',[]):
        lines.append(f"|{','.join(map(str,m['measures']))}|{m['noteCount']}|{','.join(map(str,m['pattern']))}|{m['localComplexity']['transitionCount']}|{m['localComplexity']['intervalEntropyBits']:.5f}|")
    lines+=['','## 全部转换','','|转换|小节|槽位|拍位置|秒|BPM|','|---|---:|---:|---|---:|---:|']
    for t in r.get('transitions',[]):
        p=t['at'];lines.append(f"|{t['fromSubdivision']}→{t['toSubdivision']}|{p['measure']}|{p['slot']}/{p['slots']}|{p['beat']}|{p['seconds']:.6f}|{p['bpm']}|")
    lines+=['','## BPM / DELAY / MEASURE 上下文','','|命令|参数|小节|槽位|秒|','|---|---|---:|---:|---:|']
    for c in r.get('timingCommands',[]):lines.append(f"|{c['command']}|{c['argument']}|{c['measure']}|{c['slot']}|{c['seconds']:.6f}|")
    (out/'nekokujira-analysis.md').write_text('\n'.join(lines)+'\n')
