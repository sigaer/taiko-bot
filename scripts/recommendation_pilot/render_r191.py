"""Final owner-facing R1.9.1 comparison, separate from private debug evidence."""
import json
from collections import Counter
from pathlib import Path

COURSES = {1: '简单', 2: '普通', 3: '困难', 4: '鬼', 5: '里鬼'}


def fmt(value):
    return f'{value:,}' if type(value) is int else '—' if value is None else str(value)


def label(row):
    return f"{row['title']} {COURSES[row['level']]} ★{row['star']}"


def before_after(old, new):
    return f'{fmt(old)} → {fmt(new)}' if old != new else fmt(new)+'（保留）'


def reason(d):
    a = d['acceptance']; reasons = []
    if a['negativeStructureEvidence']:
        reasons.append('同结构多歌曲族负残差未解决，撤回稳定／挑战数值；不据此断言技术短板')
    for change in a['changes']:
        if change['reason'] == 'medium_error_lower_bound_preserves_v1_stable_gap':
            reasons.append('稳定目标使用'+change['intervalSource']+'个人误差下界，并扣除V1稳定/PB分差'+fmt(change['v1StableGap']))
        elif change['reason'] == 'simple_structure_empirical_challenge_quantile':
            reasons.append('简单结构挑战采用所选模型的既有样本外残差Q75；受双模型区间与原Core/B4约束')
    if a['ownerAcceptedTargetRetained']:
        reasons.append('保留上一轮Owner已认可且仍通过约束的目标')
    if d['confidence'] == 'Insufficient':
        reasons.append('独立个人校准证据不足，不生成数值')
    elif d['confidence'] == 'Low' and not a['negativeStructureEvidence']:
        reasons.append('个人预测误差偏大，继续暂缓数值推荐')
    if not reasons:
        if a['simpleStructure']['eligible'] and not a['challengeEvidence']['eligible']:
            reasons.append('结构筛查通过；现有个人证据未同时满足挑战上调条件，保留原结果')
        else:
            reasons.append('本轮定向修正规则未改变原目标')
    if any(x['blocked'] for x in a['cohortAudit']):
        reasons.append('跨Q25至Q75缺少充分个人证据，抑制目标')
    return '；'.join(dict.fromkeys(reasons))


def focus_ids(report):
    return list(dict.fromkeys(r['canonicalChartId'] for r in report['feedback']['records']
        if r['sheet'] == '重点回归' or r['verdict'].startswith('slightly_low')))


def write(report, out):
    rows = {r['canonicalChartId']: r for r in report['rows']}
    decisions, old = report['decisions'], report['previousDecisions']
    feedback = {r['canonicalChartId']: r['ownerComment'] for r in report['feedback']['records']}
    changed = Counter(r['kind'] for r in report['changes'])
    lines = ['# BOT-R1.9.1 最终稳定目标与PB挑战验收', '',
        '**Code Validation Passed；Prediction Validation Pending；Real Recommendation Review Pending；Owner Accepted / Rejected：待Owner填写。**', '',
        '上一轮R1.9为部分接受。本轮保留原始Owner反馈，更新后的目标没有自动继承“已接受”。这是最后一次定向目标决策修正，交付后冻结R1.9，停止算法扩展。', '',
        '## 基线与验证范围', '',
        f"实际起点：`{report['source']['baselineSHA']}`；R1.9实现：`{report['source']['r19ImplementationSHA']}`。原候选分支。",
        'V1、V2、M0及R1.3–R1.9预测器与历史输出保持不变。使用同一冻结快照、20次/秒计分和已有Cohort，复用1,439张候选的已有节奏提取。本轮没有重新预测、重新解析谱面、导出Cohort或扫描曲库。',
        f"定向测试：{report['validation']['targetedTests']}。检查了{report['validation']['candidates']}张候选、{report['validation']['executableActionsVerified']}个执行动作的计分可达性及原B4，原始模型/反馈摘要均未变化。",
        '本轮规则受到Owner反馈启发，不能再把这些案例当独立验证。原R1.9留出误差只属于原预测器，不用来声称R1.9.1挑战目标质量已通过；没有新增试打标签。', '',
        '## Confidence语义', '',
        '|等级或字段|实际含义|', '|---|---|',
        '|High|两种不同逻辑的模型分别有歌曲族隔离的样本外校准支持，区间相容，无未解决负向结构证据；不是成功率。两模型使用同一玩家快照，不声称统计独立实验。|',
        '|Medium|至少一套有效个人证据，但存在部分缺失或支持不够强；稳定目标需要更保守的误差与稳定分差约束。|',
        '|Low|误差偏大，或已有未解决的多歌曲族负向结构证据；暂停数值推荐。|',
        '|Insufficient|缺少足够独立个人证据或计分前提不成立；不生成数值。|',
        '|Unknown|信息不足；不会单独授予Medium，也不会仅因缺少节奏资料否决普通推荐。|',
        '|Normal Performance|同类样本的调整残差没有复现明显偏差；不等于已证明掌握某项技术。|',
        '|V2 Stable|不支持。PB Q25参考仍单列，不作为稳定估计，也不替代原B4的V1稳定证据。|', '',
        '## 本轮决策变化', '',
        '1. 已有多歌曲族负残差超过原校准误差阈值、但专项复现不足时，保留Unknown解释并暂停数值。不给不足的专项样本硬算一个扣分值。',
        '2. Medium稳定目标使用按误差支持选中的模型的经验区间下界，再扣除V1原始PB与稳定分的差额；即使PB挑战已经被抑制，也执行这个约束。低于当前PB时不另造提升目标。',
        '3. 简单结构采用真实8/16分拍占多数，无更快或重复不规则分拍、12↔24切换和密集24分连续段，并以允许训练族的Q75确定BPM与密度/连续长度联合负荷范围。筛查不等于技术掌握，仍要求双模型High与两侧各至少5族的专项残差支持。',
        '4. 满足条件的PB挑战用所选模型“校准中心＋既有局部样本外残差Q75×计分参考”，再受两模型区间上界、原Core PB、B4伸展幅度和20秒速计分限制。Q75是本次明确的挑战位置策略，不是个人75%达成率，也没有统一加分。',
        '5. 上一轮已认可的有效目标保留；Owner接受不能绕过新增负向证据或计分/B4约束。', '',
        f"原等级：{report['previousConfidence']}；新等级：{report['confidence']}。",
        f"可执行目标：{report['actions']}；发生数值或有无变化：{dict(changed)}。保留上一轮认可结果{report['validation']['acceptedRecommendationsRetained']}条。", '',
        '## 重点回归与简单谱面', '',
        '|歌曲|稳定目标：R1.9→R1.9.1|PB挑战：R1.9→R1.9.1|等级：前→后|原因|', '|---|---|---|---|---|']
    for chart in focus_ids(report):
        d, before = decisions[chart], old[chart]
        scores = [before_after(before['targets'][k]['executableTarget'], d['targets'][k]['executableTarget']) for k in ('stable', 'pb_challenge')]
        lines.append(f"|{label(rows[chart])}|{scores[0]}|{scores[1]}|{before['confidence']} → {d['confidence']}|{reason(d)}|")
    lines += ['', 'YouTube主题曲在R1.9只有稳定目标、挑战为空。本轮检查能否生成有独立支持的PB挑战；原“目标偏低”反馈完整保留，没有改写为对某个不存在的旧挑战值的评价。', '',
        '## 逐曲决策依据', '']
    for chart in focus_ids(report):
        row, d = rows[chart], decisions[chart]; a = d['acceptance']
        lines += [f'### {label(row)}', '', '上一轮Owner反馈：'+feedback[chart], '', reason(d),
            f"当前PB {fmt(row['currentPB'])}；计分参考 {fmt(row['scoreCeiling'])}；Cohort Q25/Q50/Q75："+' / '.join(fmt(d['cohort'][k]) for k in ('q25','q50','q75'))+'。',
            f"位置（PB/稳定/挑战）：{d['cohort']['positions']}。"]
        if a['negativeStructureEvidence']:
            for model, signal in a['negativeStructureEvidence'].items():
                lines.append(f"- {model}同结构拟合{signal['trainFamilies']}族，调整残差中位数{signal['trainMedian']:.3%}，Q75 {signal['trainQ75']:.3%}；内部校准{signal['auditFamilies']}族，中位数{signal['auditMedian']:.3%}。支持风险阻断，不支持精确数值扣分。" if signal['auditMedian'] is not None else f'- {model}负向结构证据：{signal}。')
        if a['challengeEvidence']['eligible']:
            e = a['challengeEvidence']
            lines.append(f"选中{e['sourceModel']}；校准中心{fmt(e['correctedCenter'])}；{e['familyCount']}个既有内部校准族的残差Q75为{e['residualQ75']:.3%}；原提案{fmt(e['rawProposal'])}，经约束后{fmt(e['boundedProposal'])}。")
            lines.append('个人证据上界：'+str(e['bounds'])+'。')
        s = a['simpleStructure']
        lines.append(f"结构筛查：{'通过' if s['eligible'] else '未通过'}；实际BPM最大值{fmt(s['values']['maxBPM'])}，局部密度{fmt(s['values']['localDensity'])}，最长16分连续音数{fmt(s['values']['run16'])}；拟合族范围{str(s['bounds'])}。")
        failed = [k for k, v in s['checks'].items() if not v]
        if failed:
            lines.append('未通过项：'+', '.join(failed)+'。')
        lines.append('')
    lines += ['## Cohort逐目标核查', '',
        f"全部{len(report['cohortPositions'])}个稳定/挑战槽位均记录Q25/Q50/Q75位置；实际执行Q25→Q75跨越{len(report['executedCrossings'])}个；缺少充分个人支持而抑制的跨越{len(report['blockedCrossings'])}个。",
        'Q75不是个人上限。跨越必须有双模型强个人证据、相容区间及可复核的专项残差样本；Normal标签本身不能放行。ESS仅评价群体参考质量。', '',
        '|类型|目标位置分布|', '|---|---|']
    for kind in ('stable', 'pb_challenge'):
        positions = Counter(x['position'] for x in report['cohortPositions'] if x['kind'] == kind and x['target'] is not None)
        lines.append(f'|{kind}|{dict(positions)}|')
    for x in report['executedCrossings']:
        lines.append(f"\n- {label(rows[x['canonicalChartId']])} / {x['kind']}：{fmt(x['target'])}；Q25 {fmt(x['cohort']['q25'])}，Q75 {fmt(x['cohort']['q75'])}；独立证据 {x['independentSupport']}。")
    lines += ['', '## 最终Top20', '']
    for kind, selected in report['models'].items():
        lines += [f"### {'稳定' if kind == 'stable' else 'PB挑战'}", '', '|名次|歌曲|当前PB|R1.9目标|R1.9.1目标|等级|B4|', '|---:|---|---:|---:|---:|---|---|']
        for item in selected:
            chart = item['canonicalChartId']
            lines.append(f"|{item['rank']}|[{label(item)}]({item['viewerUrl']})|{fmt(item['currentPB'])}|{fmt(old[chart]['targets'][kind]['executableTarget'])}|{fmt(item['selectedAction']['targetScore'])}|{item['confidence']}|{item['group']} / {item['actionability']['readiness']}|")
    lines += ['', '## Owner最终验收与停止条件', '',
        'Excel保留原Owner评价，并给R1.9.1留出新的接受/拒绝填写位置。没有替Owner选择模型胜负。',
        'Code Validation Passed。Prediction Validation Pending。Real Recommendation Review Pending。Owner Accepted / Rejected：待Owner填写。',
        '没有修改生产默认、真实成绩或数据库；没有部署、合并main、创建Release或修改Viewer。交付后冻结R1.9，不继续算法扩展。', '']
    (out/'final-acceptance-report.md').write_text('\n'.join(lines))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(); parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args(); write(json.loads(args.report.read_text()), args.report.parent)
