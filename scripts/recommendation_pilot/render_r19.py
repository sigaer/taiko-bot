"""Private, readable owner report; implementation logs stay out of the workbook."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True

COURSES={1:'简单',2:'普通',3:'困难',4:'鬼',5:'里鬼'}


def fmt(value):
    if value is None:return '—'
    if isinstance(value,float):return f'{value:,.2f}'
    return f'{value:,}' if isinstance(value,int) else str(value)


def percent(value):
    return f'{value:.3%}' if isinstance(value,(int,float)) else '—'


def label(row):
    return f"{row['title']} {COURSES.get(row['level'],row['level'])} ★{row.get('star','?')}"


def reason(decision):
    q=decision['quality'];parts=[]
    for model,item in q.items():
        err=item.get('medianAbsoluteNormalizedError')
        parts.append(f"{model}局部样本外误差{err:.2%}" if err is not None else f'{model}残差证据不足')
    parts.append('校准区间'+decision['agreement']['state'])
    if decision['personalRhythm']['status']=='Unknown':parts.append('专项节奏证据未知')
    else:parts.append('专项节奏：'+decision['personalRhythm']['status'])
    for kind,t in decision['targets'].items():
        if t.get('personalIntervalLimited'):parts.append('稳定目标受所选模型误差下界约束')
        if t.get('cohortReduced'):parts.append('跨群体分位风险使目标退到个人误差下界')
        if 'cohort_q25_to_q75_crossing_unsupported' in t['reasons']:parts.append('缺少跨Q25至Q75的个人专项证据，抑制目标')
        if 'unresolved_model_divergence' in t['reasons']:parts.append('分歧未解决，暂缓挑战')
    return '；'.join(dict.fromkeys(parts))


def case_report(case, chart):
    row=case['row'];d=case['decision'];p=case['predictions'];structure=case['rhythm'];lines=[]
    lines += [f"# {label(row)} — R1.9 详细分析",'',f'Canonical Chart ID：`{chart}`。',
        f"当前PB **{fmt(row['currentPB'])}**；20秒速Core计分参考 **{fmt(row['scoreCeiling'])}**。该值是模型计分尺度，不能称为物理极限或玩家能力上限。",'',
        '## 修正前后','', '|阶段|V1稳定|V1 PB|V2稳定|V2 PB分布代理|V2 PB|', '|---|---:|---:|---|---:|---:|']
    historical=case.get('historical')
    if historical:
        old={n:historical['models'][n] for n in ('V1','V2')}
        lines.append(f"|历史R1.8|{fmt(old['V1']['stableScoreEstimate'])}|{fmt(old['V1']['predictedPB'])}|不支持|{fmt(old['V2']['stableScoreEstimate'])}|{fmt(old['V2']['predictedPB'])}|")
    lines.append(f"|R1.9严格分组重算|{fmt(p['V1'].get('stableScoreEstimate'))}|{fmt(p['V1'].get('predictedPB'))}|不支持|{fmt(p['V2'].get('stablePBProxy'))}|{fmt(p['V2'].get('predictedPB'))}|")
    if historical:
        lines += ['', f"历史ActualPB − PredictedPB：V1 {row['currentPB']-old['V1']['predictedPB']:,}；V2 {row['currentPB']-old['V2']['predictedPB']:,}。这说明历史快照预测高于/低于已观测PB，不能单凭该差值认定未来挑战一定不可达或存在个人专项短板。"]
    lines += ['', '|模型|校准PB|经验误差区间|局部残差误差|残差校准家族|预测邻居家族|', '|---|---:|---|---:|---:|---:|']
    for model in ('V1','V2'):
        q=case['quality'][model];interval=q.get('interval')
        lines.append(f"|{model}|{fmt(q.get('correctedPB'))}|{' – '.join(fmt(v) for v in interval) if interval else '未知'}|{percent(q.get('medianAbsoluteNormalizedError'))}|{q.get('familyCount',0)}|{len(p[model].get('neighborFamilies',[]))}|")
    old_d=case.get('historicalDecision') or {};targets=d['targets']
    lines += ['',f"历史Full稳定 / 挑战：{fmt(old_d.get('targets',{}).get('stable',{}).get('executableTarget'))} / {fmt(old_d.get('targets',{}).get('pb_challenge',{}).get('executableTarget'))}。",
        f"最终稳定 / 挑战：**{fmt(targets['stable']['executableTarget'])} / {fmt(targets['pb_challenge']['executableTarget'])}**；可信等级 **{d['confidence']}**。",reason(d),
        '', '## 谱面结构','',f"提取状态：{structure['extractionStatus']}；音符 {structure.get('noteCount','未知')}；小节 {structure.get('measureCount','未知')}。"]
    s=structure.get('summary',{});f=structure.get('features',{})
    lines += [f"12→24：{s.get('transitions12To24','未知')}；24→12：{s.get('transitions24To12','未知')}；最长连续12 / 16 / 24音数：{s.get('longestContinuousNotes','未知')}；最长混合段 {s.get('longestMixedNotes','未知')}音。",
        f"分拍比例 12 / 16 / 24：{fmt(f.get('ratio12'))} / {fmt(f.get('ratio16'))} / {fmt(f.get('ratio24'))}；转换频率 {fmt(f.get('transitionFrequency'))}；局部最大密度 {fmt(f.get('localDensity'))} 音/秒；最长连续段 {fmt(f.get('longestSection'))}音。",
        f"DON/KAT交替率 {fmt(f.get('colorAlternation'))}；最长同色 {fmt(f.get('sameColorRun'))}音；BPM范围差 {fmt(f.get('bpmRange'))}；DELAY数量 {fmt(f.get('delayCount'))}。",
        '完整实际音符、拍号、颜色序列、位置、局部32音窗口、重复模式及连续段保存在私有 rhythm-sequences.jsonl.gz。',
        '', '## 玩家同结构残差','', '|模型|训练家族|内部校准家族|训练调整残差|内部校准调整残差|局部相似度|结论|目标归一化调整|', '|---|---:|---:|---:|---:|---:|---|---:|']
    for model,v in case['personalRhythm']['perModel'].items():
        lines.append('|'+ '|'.join(map(str,[model,v.get('train',{}).get('familyCount',0),v.get('audit',{}).get('familyCount',0),percent(v.get('train',{}).get('median')),percent(v.get('audit',{}).get('median')),fmt(v.get('featureSimilarity')),v['status'],percent(v.get('normalizedAdjustment',0))]))+'|')
    lines += ['', '|模型|角色|相似谱面|相似度|原始残差（分）|调整后归一化残差|', '|---|---|---|---:|---:|---:|']
    for model,v in case['personalRhythm']['perModel'].items():
        for match in v.get('matches',[])[:12]:
            c=match['canonicalChartId'];song,course=c.split(':')[1::2]
            lines.append(f"|{model}|{match['role']}|[{c}](https://viewer.sakura-bot.cn/songs/{song}?difficulty={course})|{match['similarity']:.3f}|{fmt(match['residual'])}|{match['adjustedResidual']:.4%}|")
    lines += ['', '负残差表示模型高估。只有跨多歌曲族、拟合与内部校准集复现的负关联才影响数值；单曲、Unknown或模型高估都不能直接证明玩家有技术短板。内部校准用于构造规则，最终留出另外评估。',
        '', '## 分歧来源','']
    for model,v in d['explanation']['models'].items():
        lines += [f"- {model}：{v['algorithm']}；邻居 {v['neighbors']}，不同族 {len(v['neighborFamilies'])}；偏差校正 {percent(v['calibrationBias'])} × ceiling。",
            f"  六维需求（统一98%参考精度，非目标自身成绩）：{v.get('sixDimensionDemand')}。"]
        neighbor=p[model].get('neighborEvidence',[])[:8]
        lines.append('  前8个实际预测近邻：'+'；'.join(f"{n['canonicalChartId']}（distance={n['distance']:.3f}）" for n in neighbor))
    if historical:
        lines += ['历史V1稳定值来自Core的个人容量、谱面需求及精度约束；PB值使用PB容量和计分约束。历史V2相应字段来自邻居PB/计分参考比例的Q25投射，并非反复试打稳定分；其PB预测使用中位比例。两者的证据表示与近邻空间不同，原始差额不能直接解释为置信差额。']
        old1=historical['models']['V1'];old2=historical['models']['V2']
        if number(old1.get('stableScoreEstimate')) and number(old2.get('stableScoreEstimate')):
            lines += [f"历史所列差额 {abs(old1['stableScoreEstimate']-old2['stableScoreEstimate']):,} 分来自V1稳定估计与V2跨谱PB代理，字段语义不同。真实PB预测的历史差额为 {abs(old1['predictedPB']-old2['predictedPB']):,} 分。"]
    lines += [f"R1.9关系：{d['agreement']['state']}。目标来源按独立局部误差排序选择；稳定目标保留V1语义，并受误差、计分和原B4约束。完整近邻及容量、主要结构差异保存在comparison.json。",'',
        '## Cohort及最终决策','',f"原本地Cohort：{row.get('cohort')}。",
        f"当前PB / 最终稳定 / 最终挑战位置：{d['cohort']['positions']}；ESS {fmt(d['cohort']['ESS'])}，IQR {fmt(d['cohort']['IQR'])}。",
        'ESS只评价群体参考质量，分位数不是个人上限，不直接产生目标。']
    for kind,t in targets.items():lines.append(f"- {kind}：选中模型 {t['sourceModel']}，提案 {fmt(t['rawTarget'])}，执行 {fmt(t['executableTarget'])}；原因 {t['reasons']}。")
    return '\n'.join(lines)+'\n'


def number(v):return type(v) in (int,float)


def write(report, output):
    lines=['# BOT-R1.9 最终验证与Owner验收报告','',
        'Code Validation '+('Passed' if report['validation']['codeValidation']=='Code Validation Passed' else 'Pending')+'；Prediction Validation Pending；Real Recommendation Review Pending；Owner Accepted / Rejected：未填写。',
        '代码检查不等于算法质量验收。以下是同一冻结玩家快照的真实候选输出，未来试打与推荐可用性仍需Owner评价。',
        '', '## 范围及身份','',
        '基线：8180b20b15395356a46a1d071cae33b2b5c40f74；原candidate/bot-r1-algorithm-optimization分支。保留历史R1.3–R1.8、M0和生产默认；没有部署、合并main、Release、Viewer修改、Cohort重导出或业务数据写入。',
        '需求ID `song:954:course:5` 实际为Central Dogma Pt.1；彁里鬼是 `song:993:course:5`。曲名和历史772000/862300共同核实，报告保留两者。',
        '按要求尝试三个并行子代理，三者均缺少工具权限，未修改文件；Lead完成各模块。一名子代理对隔离协议做了文本审查，发现内部残差的间接标签依赖，已修正。',
        '', '## 数据隔离与校准','',
        f"输入：{report['predictionCounts']}。历史25条Owner Review只用于排除独立验证身份，未使用评价结果训练或验证；历史ownerReview字段和M0–M3 Top20歌曲族也留在训练。留出排除这些明确历史审阅身份，不代表这些歌曲从未出现在历史全候选预测中；本轮重点回归也不构成新的Owner独立标签。",
        '外层train / validation / final holdout按歌曲族固定分割；训练目标再排除整个外层训练折。每个训练上下文在预测前划分fit / select / calibration家族：只用fit生成基础预测，fit残差用三折OOF；select选择不校准/全局中位数/连续近邻12、24、48；calibration拟合误差区间与质量阈值。没有把calibration自身当作最终验证，也没有最后重拟合到更大的训练池。',
        '通用残差不依赖节奏提取。归一化使用20次/秒Core计分上限，PB超过此参考值的记录保留但不用于归一化残差。V2稳定估计为空，Q25 PB代理单列；V2 Only因缺少原B4稳定证据不能产生可执行动作。Full中V2提出的目标仍须独立V1原B4支持。',
        '六维是Core在固定98%参考精度下的需求值；不是用定数、密度冒充六维，也不从目标自身成绩建立需求。相似匹配允许跨难度和星级，按连续标准化距离排序，剔除同歌曲族；保留实际距离与主要差异。',
        '实现期重跑缘于角色隔离、距离尺度一致性、稳定/挑战顺序和六维语义修复；未依据最终留出误差选择超参数。最终度量在冻结协议后报告，不声称多次独立试验。',
        '', '## 覆盖','',f"节奏：{report['coverage']['rhythm']}。",f"预测：{report['coverage']['modelOutputs']}。",f"通用残差质量：{report['coverage']['generalResidual']}。",f"无可用节奏画像但仍有通用残差判断：{report['coverage']['generalKnownWithoutRhythm']}。",f"校准区间一致性：{report['coverage']['agreement']}。",
        '', '## 分阶段样本外误差','', '|模型|阶段|可校准同口径谱面 / 家族|原始MAE|校准MAE|节奏后MAE|原始中位绝对误差|校准中位绝对误差|校准带符号中位残差|', '|---|---|---|---:|---:|---:|---:|---:|---:|']
    for model,stages in report['validationMetrics'].items():
        for stage,v in stages.items():
            a,b,c=v['rawCommon'],v['calibrated'],v['rhythmCalibrated']
            lines.append('|'+ '|'.join(map(str,[model,stage,f"{b['count']} / {b['families']}",fmt(a['MAE']),fmt(b['MAE']),fmt(c['MAE']),fmt(a['medianAbsoluteError']),fmt(b['medianAbsoluteError']),fmt(b['medianSignedResidual'])]))+'|')
    lines += ['', '全量原始可预测样本与可校准共同子集分别记录，禁止选择覆盖不同的集合声称误差改善。难度、六维三分位、节奏组、邻居数量分组及残差分布在私有JSON；校准区间覆盖率和有符号偏差在validation.json。稳定估计没有重复试打标签，因此不能被称为已校准稳定成功率。',
        '', '## 节奏画像最终留出核查','', '|模型|节奏组|最终留出家族|调整残差中位数|训练画像|训练/最终留出一致|', '|---|---|---:|---:|---|---|']
    for model,groups in report['validation'].get('finalRhythmHoldout',{}).items():
        for group,data in groups.items():
            lines.append(f"|{model}|{group}|{data['finalHoldout']['familyCount']}|{percent(data['finalHoldout']['median'])}|{data['trainingStatus']}|{data['trainFinalHoldoutAgreement']}|")
    lines += ['', '最终留出在此只评估，未反馈到画像、阈值、选参或目标。',
        '', '## 可信等级与目标','', '|组合|High|Medium|Low|Insufficient|稳定动作|挑战动作|', '|---|---:|---:|---:|---:|---:|---:|']
    for variant,a in report['audit'].items():
        lines.append('|'+ '|'.join(map(str,[variant,*[a['confidence'].get(k,0) for k in ('High','Medium','Low','Insufficient')],a['executable']['stable'],a['executable']['pb_challenge']]))+'|')
    lines += ['', f"历史Full等级：{report['historicalConfidence']}。新等级来自各模型独立校准误差的中位数/Q75和实际局部家族证据；没有虚构个人成功率。High仍是证据等级，不能等于推荐效果已通过。",f"Full跨分位提案：{report['audit']['Full Model']['crossing']}；被抑制：{report['audit']['Full Model']['crossingBlocked']}。",
        '', '## Rhythm与Cohort实际贡献','',f"Full相对V1+V2+Cohort实际执行目标变化：{report['fullRhythmIncrement']}。若变化为0，就表示本快照没有被证据支持的数值增益，不可将新增提取覆盖等同于推荐提升。"]
    for component,a,b in (('Rhythm','Full Model','V1 + V2 + Cohort'),('Cohort','V1 + V2 + Cohort','V1 + V2')):
        for kind in ('stable','pb_challenge'):
            changed=[(c,d[a]['targets'][kind]['executableTarget'],d[b]['targets'][kind]['executableTarget']) for c,d in report['decisions'].items() if d[a]['targets'][kind]['executableTarget']!=d[b]['targets'][kind]['executableTarget']]
            lines += ['',f'### {component} / {kind}：{len(changed)}张目标变化','',
                '|歌曲|加入组件前|加入组件后|前 / 后等级|原因|','|---|---:|---:|---|---|']
            by_chart={r['canonicalChartId']:r for r in report['rows']}
            for chart,after,before in changed:
                da,db=report['decisions'][chart][a],report['decisions'][chart][b]
                lines.append(f"|{label(by_chart[chart])}|{fmt(before)}|{fmt(after)}|{db['confidence']} / {da['confidence']}|{reason(da)}|")
            if not changed:lines.append('|—|—|—|—|本快照无数值变化|')
    lines += ['', '## 最终PB推荐Top20','']
    for kind,selected in report['models']['Full Model'].items():
        lines += [f"### {'稳定目标' if kind=='stable' else 'PB挑战'}",'', '|排名|歌曲|当前PB|目标|等级|B4组|', '|---:|---|---:|---:|---|---|']
        for r in selected:lines.append(f"|{r['rank']}|[{label(r)}]({r['viewerUrl']})|{r['currentPB']:,}|{r['selectedAction']['targetScore']:,}|{r['confidence']}|{r['group']} / {r['actionability']['readiness']}|")
        if not selected:lines.append('|—|证据不足，无可执行目标|||||')
        historical={r['canonicalChartId'] for r in report['historicalFull'][kind]}
        lines.append(f"\n与历史Full同类型Top20重合 {len(historical&{r['canonicalChartId'] for r in selected})} 首；其余变化不能直接解释为质量提升。")
    lines += ['', '## M0 / V1 / V2 / Full对照','',
        'M0–M3使用历史冻结35IPS输出；新V1/V2/Full统一20IPS并改变训练隔离口径，所以M0只能作为历史行为对照。原先评分与推荐函数及冻结80动作不修改。V1/V2分别报告，不平均。完整各模型Top20见Excel和私有comparison.json。',
        '', '## 过高、过低与尚未验证事项','',
        '过高风险使用负残差、跨分位、区间分歧和未知技术前提检测；过低风险使用正残差和“已无正向提升”结果检查。以下使用校准PB预测与已观测PB比较，不把预测值冒充最终执行目标，也不把残差当成未来试打接受或拒绝标签。']
    for model,data in report['validation'].get('finalHoldoutDiagnostics',{}).items():
        lines += ['',f"### {model} 最终留出",'',
            f"经验10–90误差区间覆盖 {data['covered']} / {data['count']}（{percent(data['empiricalCoverage'])}）；这不是个人成功率，也不是保证80%覆盖的区间。",
            '', '|方向|歌曲|已观测PB|校准PB预测|Actual − Predicted|最终稳定 / 挑战|', '|---|---|---:|---:|---:|---|']
        for direction,key in (('高估','mostOverpredicted'),('低估','mostUnderpredicted')):
            for r in data[key]:
                targets=report['decisions'][r['canonicalChartId']]['Full Model']['targets']
                lines.append(f"|{direction}|{r['title']}|{fmt(r['actualPB'])}|{fmt(r['calibratedPB'])}|{fmt(r['residual'])}|{fmt(targets['stable']['executableTarget'])} / {fmt(targets['pb_challenge']['executableTarget'])}|")
    lines += ['',
        '最终结论保留Prediction Validation Pending和Real Recommendation Review Pending；Owner评价留空。特别是Unknown专项画像、极端高难度邻域稀疏、V2没有稳定估计，以及PB快照缺少尝试次数，都限制结果解释。',
        '交付后停止扩展；等待Owner验收，不自动部署或替换生产默认。']
    (output/'final-validation-report.md').write_text('\n'.join(lines)+'\n')
    for chart,case in report['ownerReview'].items():
        name='nekokujira-analysis.md' if chart=='song:1096:course:5' else 'ka-ura-analysis.md' if chart=='song:993:course:5' else chart.replace(':','-')+'-analysis.md'
        (output/name).write_text(case_report(case,chart))
    # Complete machine-readable debug remains private; this is a readable model list.
    comparison=['# M0 / V1 / V2 / Full Top20对照','']
    for variant,kinds in report['models'].items():
        for kind,rs in kinds.items():
            comparison += [f'## {variant} / {kind}','']
            comparison += [f"{r['rank']}. {label(r)}：{r['currentPB']:,} → {r['selectedAction']['targetScore']:,}；{r['confidence']}" for r in rs] or ['无可执行目标。']
    for name,rs in report['historicalModels'].items():
        comparison += [f'## {name} 历史35IPS','']+[f"{r['rank']}. {label(r)}：{r['currentPB']:,} → {r['selectedAction']['targetScore']:,}" for r in rs]
    for kind,rs in report['historicalFull'].items():
        comparison += [f'## 历史R1.8 Full 20IPS / {kind}','',
            '历史稳定目标曾混用V2 PB代理语义；冻结保留供行为对照。','']
        comparison += [f"{r['rank']}. {label(r)}：{r['currentPB']:,} → {r['selectedAction']['targetScore']:,}；{r.get('confidence','历史基线')}" for r in rs]
    (output/'model-comparison.md').write_text('\n'.join(comparison)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard
    install_readonly_guard(args.report.parent)
    write(json.loads(args.report.read_text()),args.report.parent)
