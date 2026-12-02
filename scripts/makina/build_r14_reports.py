"""Render review documents from disclosure-controlled aggregates, without production IO."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
DATA=ROOT/'reports/makina/r1.4'
DOC=ROOT/'docs/makina'


def read(name):
    return json.loads((DATA/f'r1.4-{name}.json').read_text())


def text(value):
    if isinstance(value,str) and value.startswith('SUPPRESSED'):
        return '抑制（小样本/互补）'
    if isinstance(value,dict):
        if set(value)=={'yes','no_or_unconfirmed'}:
            return f"{text(value['yes'])} / {text(value['no_or_unconfirmed'])}"
        if 'status' in value and set(value)<={'n','status'}:
            return text(value['status'])
        if 'P50' in value:
            return 'n='+text(value.get('n'))+'；分位数='+ '/'.join(text(value.get('P'+str(p),'—')) for p in (10,25,50,75,90))
        return '；'.join(f'{k}: {text(v)}' for k,v in value.items())
    if isinstance(value,list):
        return '、'.join(text(v) for v in value)
    return str(value)


def table(headers, rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+
                     ['| '+' | '.join(text(v).replace('|',' / ').replace('\n',' ') for v in row)+' |' for row in rows])


def save(name, body):
    (DOC/name).write_text(body.strip()+'\n')


def leaves(value,prefix):
    if isinstance(value,dict):
        for k,v in value.items():
            yield from leaves(v,f'{prefix}.{k}')
    elif isinstance(value,list):
        for k,v in enumerate(value):
            yield from leaves(v,f'{prefix}[{k}]')
    else:
        yield prefix,value


def main():
    p,c,a,m,e,ach,sim,config=[read(n) for n in ('population','catalog','activity','missions','economy','achievements','simulation','config')]
    n=p['verified_readable_native']
    analytic=sim['analytical']
    counts=c['recommendation_supply']
    stats=table(['指标','正向样本','均值','P10','P25','P50','P75','P90'],
        [(k,v.get('n'),v.get('mean','抑制'),*[v.get(f'P{x}','抑制') for x in (10,25,50,75,90)]) for k,v in p['metrics'].items()])
    supply_table=table(['类别','有候选 / 无候选或未确认','候选数（全体）','候选数（正向）','独立谱面（正向）'],
        [(k,v['accounts_with_candidate'],v['candidates_all'],v['candidates_positive'],v['charts_positive']) for k,v in counts['categories'].items()])
    activity_table=table(['窗口','至少一次可信游玩记录 / 未确认','可见活跃日期下限（正向）','可见更新谱面（正向）'],
        [(d+' 天',v['active_accounts'],v['visible_dates_positive_only'],v['visible_charts_positive_only']) for d,v in a['windows'].items()])
    legacy_table=table(['里程碑','阈值','确认达到 / 未确认'],[(k,v['threshold'],v['counts']) for k,v in p['legacy_thresholds'].items()])
    save('r1.4-population-report.md',f'''
# MY MAKINA R1.4 全量玩家审计报告

审计版本：2026-12-03；源码基线 `e9b9912c206ba0609fc8fdd55905cfb0c0f19dc2`；正式运行版本 `{config['version']}`。

本轮完成当前绑定快照的全量只读遍历。结论只覆盖当前选择、授权及 Publication 可验证的原生账号。任务供给与 Makina 长期经济行为的证据不足以支持立即改数值或认定已经通过全量开放的平衡性验收。生产参数保持原样，调整提案进入 Owner Review。

## 1. 总体与覆盖

扫描开始 **{p['start']}**，结束 **{p['end']}**（均上海时间），耗时 {p['seconds']} 秒。

{table(['阶段','数量'], [('绑定快照 principal',p['principal_snapshot_count']),('枚举',p['enumerated_principals']),('已遍历',p['visited_principals']),('成功解析 principal',p['resolved_principals']),('去重解析原生账号',p['unique_resolved_native']),('授权及 Publication 可读原生账号',n),('正向成绩账号 / 未确认',p['score_positive']),('Makina 全库档案',p['makina_population']),('全量遍历完成',p['complete_scan'])])}

失败/排除：`{text(p['failures'])}`。异常阶段：`{text(p['read_error_stages'])}`。`native_unavailable` 是已有授权层的保守错误，无法在不绕过授权链路时拆成缺少 Publication、receipt、对象不可读等原因；细分标记 NOT IDENTIFIABLE。解析成功但读取失败的账号不作为成绩样本；重复 principal 不重复计入成功账号。这里的差额不能全都解释为不同账号。

停止信号：{p['stopped_by_signal']}。全部已枚举 principal 都有处理结果；“全量”表示枚举范围遍历完整，不表示所有绑定都能读取、不表示副账号全覆盖，也不表示扫描窗口内所有数据库/Publication 构成同一原子快照。绑定/Publication 冲突由原生校验拒绝，不能以旧文件兜底。

A 总体：去重当前原生绑定；B 总体：存在可信正向成绩；C 总体：Makina 账本档案；D 总体：有有效周期、任务接受或验证事件的 Makina 档案。所有供给统计分母为 {n} 个可读 grant；不能将 C/D 的缺席算作任务失败或零收入。

## 2. 资历与成绩下限

{stats}

Coverage：`{text(p['coverage'])}`。没有完整清单证明，以上均为 **positive lower bound**，未知不填零。DF 正向样本分位数不能扩写为全体 DF 分布。历史成绩不按当前 CN shelf 过滤。

来源：`{text(p['sources'])}`。收藏规模：`{text(p['size_strata'])}`。这些是描述性规模分组，不是新手/熟练/老玩家的互斥分类，也不证明注册资历。

{table(['难度','至少一条有效记录 / 未确认'],[(k,v) for k,v in p['courses'].items()])}

难度编码 1/2/3/4/5 对应简单/普通/困难/鬼/里。覆盖表示“至少一条可证记录”，不表示该难度完整率；里谱单独统计。

## 3. 曲库与展示任务供给

曲库 revision：`{c['revision']}`。官方 CN 当前有效歌曲 {c['cn_songs']} 首、谱面 {c['cn_charts']} 张；实际运行 eligible 谱面 {c['runtime_eligible_charts']} 张，官方与运行交集差异 {c['official_runtime_difference']} 张。曲库文件 SHA 见匿名制品。

各难度谱面：`{text(c['by_course'])}`；星级谱面：`{text(c['by_stars'])}`；源歌曲 shelf 状态：`{text(c['song_shelf_states'])}`（0 上架、1 下架、2 OTHER）。当前成绩与 shelf 交集采用完整计数可验证子集：`{text(a['score_on_current_shelf_positive_only'])}`；交集外记录：`{text(a['score_outside_current_shelf_positive_only'])}`。这不替代 Legacy 更广泛的正向证据统计。

批次状态：`{text(counts['batch_states'])}`。有实际可用动作/其他：`{text(counts['accounts_with_actions'])}`。每账号可用动作分布：`{text(counts['valid_actions'])}`。展示涉及独立歌曲/谱面：{text(counts['distinct_displayed_songs'])} / {text(counts['distinct_displayed_charts'])}。

官方源中按谱面计算的 shelf 状态：`{text(c['chart_shelf_states'])}`。OTHER 谱面不能并入国服有效曲库；下架记录可以保留在历史成绩中。

{ supply_table }

只调用 `grant.actions()` 和 `candidates.list_candidates(grant)`，禁用动作读取中的可选凭据写入，原有凭据仍需通过原始校验。旧 Publication 批次不能借当前授权重新绑定；缺凭据不能临时制造凭据补足。统计的是“当前快照能安全读取的真实展示动作供给”，不是未来重新推荐后的潜在供给。

无动作账号计数说明缺少合约输入；不能由此断言已玩完、皇冠耗尽、算法不会生成候选或兴趣不足。动作返回前已被过滤，撤销/下架/凭据缺失/有效期各自比例不能完整拆分，标记 NOT IDENTIFIABLE。也不访问隐藏候选池猜测原因。PB 与 FLAG 的谱面去重；commission 的底层行为不重复计作多样性。

纯函数计划投影：`{text(counts['projection'])}`。该投影使用当前偏好、四周历史、皇冠和已保留目标，未调用 refresh 或生成正式 mission；与实际数据库已有计划分开。某些历史槽位保留与系统替换效果需要真实刷新才会发生，不能将 compose 投影宣称为最终真实计划。

## 4. 28/56/84 天可证明活动

{activity_table}

有可信日期账号：`{text(a['accounts_with_any_trusted_clock'])}`。最近可信游玩距今（天）：`{text(a['last_trusted_play_days_ago'])}`。时钟问题的受影响账号：`{text(a['clock_issue_accounts_nonexclusive'])}`（可重叠，不能相加）。

A 级只采 Wahlap 账号身份一致、无 merge、完整且非矛盾累计计数、有正向 stage、`played <= synced <= audit_start` 的秒级时间。`synced_at` 只用于验证先后顺序，不计入日期。Hiroba 的抓取日期、文件 mtime、Publication 创建和 QQ 查询时间都不当作游玩时间。

当前快照只保留谱面最后更新时间；同谱面更早游玩日期可能被覆盖。因此这些是**可见不同日期/更新谱面下限**，不是完整活跃天数、会话数、总次数或未来上线概率。完全没有可信日期只表示未知。

Makina A/B 事件及区间活动：`{text(a['makina'])}`。B 级必须来自原有已验证 interval，不能扩成区间内每日活跃。本轮不重建隐藏历史或触发 catch_up；可证明的全量连续快照活动频率仍为 NOT IDENTIFIABLE。

## 5. 多维交叉与任务枯竭

{table(['交叉画像','结果'],[(k,v) for k,v in p['cross_profiles'].items()])}

任何出现少于十名玩家的格子都抑制整个交叉表，避免其他表边际反推出小组。样本/契约覆盖不足时不能定位“哪一类玩家更易枯竭”。缺少探索不等于没有未玩谱面；缺少皇冠不等于已全良。

## 6. Makina 任务、经济与成就

任务账本：`{text(m)}`。

收入/支出账本：`{text(e)}`。

44 项 Journey 成就、35 项持久化 Legacy、历史承接和实时解锁的账本分布：{ach.get('status','见匿名制品')}；隐私状态：{ach.get('disclosure','按贡献人数抑制')}。不公开少量玩家的资产总和、任务条数、解锁数、个人案例、首次购买/领取时间，连可间接反推的零值也不导出。

若真实 Makina 玩家或成熟任务不足，接受率、宽限期后可判定完成率、主动放弃、系统失效/替换、偏好效果、升级时间、购买偏好全部 NOT IDENTIFIABLE。未结束周期右删失，不能当失败；completed_at/unlocked_at 是系统记录时间，不冒充 A 级 occurred_at。余额口径为 reward.sand 合计减 purchase.price；profile.sand 是累计收入缓存。

## 7. Legacy 阈值全量验证

下表是在本轮可读总体上只读计算的**已确认达到下限**，不是发放记录，也未写入 Legacy。未确认一栏包括数量下限未达到和完全不可核实；不能称作尚未达成。

{legacy_table}

Legacy 不产生 EXP、Bond 或星砂。当前广泛的历史收藏只能支持陈列和长期阶段覆盖的判断，不能证明新玩家短期可达性、玩家对双轨的理解、解锁一次获得多个称号的体验。35 个阈值逐项评审见参数台账，不根据老玩家快照自动抬高新手门槛。

## 8. 交付与开放判断

[方法与复算](r1.4-audit-methodology.md)、[经济与模拟](r1.4-economy-report.md)、[完整参数建议](r1.4-recommendations.md)。机器可读结果在 `reports/makina/r1.4/`，只包含匿名聚合。

现有证据可以判断成绩下限和当前合约供给，可以纠正过时的商店模拟；无法据少量 Journey 行为确认长期平衡性或商品吸引力。建议先观察正常玩家使用产生的足量成熟周期与只读可用展示合约，再由 Owner 决定开放范围。本轮没有修改生产参数、玩家资产、成绩、Publication、批次、配置或 Viewer，没有部署、重启或合并 main。
''')
    shop_table=table(['商品','价格','T1','T2','T3','T4','T5 最早可买周'],
        [(i['name'],i['price'],*[analytic['shop_affordability_by_tier'][i['id']][str(t)] for t in range(1,6)]) for i in config['shop']])
    sim_table=table(['对照','情景','12周 EXP/砂/等级 P50','26周 EXP/砂/等级 P50','52周 EXP/砂/等级 P50'],
        [(variant,case,*[' / '.join(text(result[str(h)][k].get('P50',result[str(h)][k].get('status'))) for k in ('exp','sand','level')) for h in (12,26,52)])
         for variant,cases in sim['cases'].items() for case,result in cases.items()])
    save('r1.4-economy-report.md',f'''
# MY MAKINA R1.4 经济与条件模拟

## 实际配置

生产 wheel `{config['version']}` 的 rules、plan、achievements、collection、legacy_catalog 五个文件与候选源码逐字节一致。加载路径和 SHA 见 `reports/makina/r1.4/r1.4-config.json`。读取安装包的真实配置，不用源码同名文件冒充运行配置。

经济版本 `{config['rules']['version']}`，归一化 `{config['rules']['normalization_version']}`。周一上海时间 00:00，宽限 {config['rules']['cycle']['grace_hours']} 小时。最高成长 100，每周最多 {config['plan']['weekly_slots']} 项、特别挑战最多 {config['plan']['challenge_limit']} 项、玩家主动替换最多 {config['plan']['replacements']} 次。历史 rules.replacement 的每类一次字段不驱动当前 R1.1 主动换任务逻辑；旧 R0 模拟不能用它替代当前 plan 规则。

实际商店来自 `collection_catalog.TITLES` 中 price 非空的 **9 件称号，共 2,180 星砂**。旧 rules.shop 为 7 件、940 星砂，包含已过时的对话/回忆扩展项目；差额 **1,240（+131.9%）**。本轮仅修复审计侧目录读取，生产配置未改。免费成就称号和五个 Legacy 称号不进入购买总价。

`r0.1.1-*` 旧报告保留为历史假设证据；其七件商品购买时间、购齐比例与购后余款不适用于当前商店。旧八画像等人数、固定概率、旧计划机制仍是合成对照，不是本轮真实完成率。旧模拟器与原始货架仅保留为历史复算，当前审计统一使用 R1.4 的九件目录，不能称旧结果为当前行为预测。

## 确定性算术边界

{table(['最高周档位','成长','该周累计 EXP','该周累计星砂'],[(x['tier'],x['growth'],x['exp'],x['sand']) for x in analytic['tiers']])}

档位奖励是逐档累加；T5 周合计 **100 EXP、80 星砂**。最多五种底层行为，Bond 每周最多 {analytic['max_weekly']['bond']}。委托不会多造一种底层行为；少于三种行为不发周档，三种最多 T4，四种以上才可能 T5。六类奖励预算仍要按已签发有效目标归一化，不能简单相加 cap 当作玩家周收入。

{table(['等级','累计 EXP','连续合法满档的最短周数'],[(k,v,analytic['level_min_full_weeks'][k]) for k,v in analytic['level_exp'].items()])}

羁绊等级最短满额周数：`{text(analytic['bond_min_full_weeks'])}`。这些是合法供给、全接受、全验证完成、足够多样性的条件极限，不是实测中位升级时间。真实升级时长及轻度/回归玩家节奏：NOT IDENTIFIABLE。

{shop_table}

单件“可买周”假定从零累计、此前不消费。按价格升序全购须支付累计价格，不能把九件独立购买周相加或各自看作顺序购入周。整店理论最短周数 T1–T5：`{text(analytic['whole_shop_by_tier'])}`。T5 连续满档 28 周才可购齐当前九件，旧 940 星砂货架为 12 周；52 周满档累计 4,160，购齐后最多余 **1,980**。这提示长期消费出口有限，但未证明实际玩家会买齐或希望新增商品。

## 实际账本可识别性

`{text(e)}`

不足十名独立玩家的汇总全部抑制，不以大量任务行冒充足量独立样本。实际购买率、各商品偏好、经验/羁绊/星砂分布、领取档位、收入来源、等级与成就解锁分布不能公开推断。未使用 Makina 的 Taiko 玩家不是零收入 Makina 用户。

## 本轮 12/26/52 周模型

每个可读原生账号权重 1，共 {n} 个；用该账号的真实收藏下限、皇冠、可见近期日期、真实候选、当前偏好与四周历史。它们只在进程内参与计算，未导出逐人模型输入。输出分位数按玩家贡献做抑制，不输出个人极值、排名或原始成绩。

模型预测项明确为 **{sim['calibrated_forecast']}**。没有拟合接受率/完成率；没有补造八种各 64 人的画像。显式规模/日期维度保留 unknown。“新手、普通、活跃、资深、回归”的真实标签不能由当前快照识别，不能将规模小等价为新手或没有日期等价为轻度。

四个情景：

1. `no_future_validated_events`：未来没有新验证事件的下边界；不声称任何人未来不会游玩。
2. `visible_dates_one_shot`：用 84 天可见活跃周计数构造重复的确定性节奏，开放周条件性完成全部可用任务；这是观察下限作为条件输入，绝非实际活跃概率或完成率。
3. `every_week_one_shot`：每周机会、全部完成；探索/皇冠/PB/FLAG 及其委托完成一次后移除，仅回访/专项保留。目标不会被无限重复兑现。
4. `renewable_ceiling`：条件性每周都有等价、全新且合法的目标与证据；这是需要额外供给的上边界，不代表能重复领取当前同一皇冠或探索。

所有路径从新增 Journey 收入零起算，用来审计前瞻增量，**不替代真实玩家期初资产**。当前无动作导致供给受限的条件零收入不能外推成刷新后的零收入或永久枯竭。

{sim_table}

七个对照均为离线算术扰动：当前规则；仅调整到均衡方向/轻松强度；回访 cap 加一项回访价值并重排；前四周档门槛各减 1；EXP base 与非零 Bond 门槛各减 1；每档星砂加 1；九件商品各减 1。采用最小整数步和真实候选集，避免任意概率扰动制造精确性；这些数值不是拟发布提案。

每个路径的完整三时点分布、T0–T5、规模分层、Lv.5/10/20/30、Bond 2/5/10、九件单独可负担/顺序购买时间见 `r1.4-simulation.json`。未达到保留 `>52 / right censored`，不只统计达成者。隐私抑制优先于输出要求。

## 敏感性与可外推范围

{table(['维度','扰动/边界'],list(sim['sensitivity'].items()))}

多维组合通过四种节奏×七种参数方案计算；移除探索、皇冠和同时移除二者、全部失效、各偏好强度的同输入结果见 sensitivity_results。B 级合法事件与 A 级在估值上无额外折价，改变比例不会改变同一已验证任务的收入；真正能产生 B 级证据的频率未知。0/1 接受与完成边界是逻辑极限，不是概率估计。

只凭当前已展示目标无法识别未来每周供给补充、替换成功率、探索余量或新皇冠速度。回归间隔 2/4/12 周仅计算合法满档的日历收入边界：`{text(analytic['return_cadence_max_income'])}`；不能据此声称真实回归模式。商品选择分为存砂（sand）、按价全购（balance/spent/owned）与单件目标（affordable），不是购买意愿模型。

现阶段可支持的调整是审计数据口径与配置来源收敛。奖励、门槛、成长曲线、价格应继续观察；没有足够可识别证据支持直接改生产数值。
''')
    decisions=[]
    full_evidence=f"{p['visited_principals']}/{p['principal_snapshot_count']} principal 完整遍历；{n} 可读原生账号；Makina 行为不足以识别真实率"
    for prefix,obj in [('rules',config['rules']),('plan',config['plan'])]:
        for path,value in leaves(obj,prefix):
            decision='MONITOR'; why=full_evidence+'；当前值的玩家行为最优性未建立'
            if '.shop[' in path:
                decision='ADJUST'; why='仅审计目录：旧 7 件/940 → 实际 9 件/2180；已修复分析加载，不修改生产 rules'
            elif path.startswith('rules.replacement'):
                decision='ADJUST'; why='审计口径改为 plan.replacements=2；旧每类一次不驱动当前主动替换，不建议修改生产'
            elif path in ('rules.version','rules.normalization_version','rules.normalized_scale','rules.achievement_sand','rules.cycle.timezone','rules.cycle.iso_start_weekday','rules.cycle.local_start_time','plan.version'):
                decision='KEEP'; why='安装包与源码 SHA 一致；保持固定周期/0 成就星砂/100 归一上限的现有契约；不宣称偏好已验证'
            elif path.startswith('rules.exp_') or path=='rules.level_cap':
                why='满档 100 EXP/周；Lv5/10/20/30 最短 5/13/41/85 周；实际达成时间 NOT IDENTIFIABLE'
            elif path.startswith('rules.bond_'):
                why='每周最多 4 Bond；Lv2/5/10 最短 2/9/37 周；真实多样性完成频率不可识别'
            decisions.append(dict(parameter=path,current=value,decision=decision,evidence=why))
    for item in config['shop']:
        weeks=analytic['shop_affordability_by_tier'][item['id']]
        decisions.append(dict(parameter='collection.'+item['id']+'.price',current=item['price'],decision='MONITOR',
            evidence=f"合法固定档收入时首次单买周数 T1–T5={text(weeks)}；真实购买意愿/等待容忍度 NOT IDENTIFIABLE"))
    for item in config['achievements']:
        decisions.append(dict(parameter='achievements.'+item['id']+'.threshold',current=item['threshold'],decision='MONITOR',
            evidence=f"{item['family']} 第{item['stage']}阶段；44 项配置完整；真实解锁/等待分布受小样本抑制，不能用当前成绩补造事件"))
    for item in config['legacy']:
        data=p['legacy_thresholds'][item['id']]
        decisions.append(dict(parameter='legacy.'+item['id']+'.threshold',current=item['threshold'],decision='MONITOR',
            evidence=f"当前可读总体 {n}，确认达到/未确认={text(data['counts'])}；lower_bound 未达不能算未完成；不抬高新手门槛"))
    for name in ('mission_acceptance_probability','mature_accepted_completion_probability','true_sessions_per_week',
                 'future_display_refresh_supply','subgroup_depletion_causality','newcomer_tenure','return_interval_distribution',
                 'purchase_preference','actual_level_time','actual_bond_time','actual_achievement_wait_time','legacy_journey_user_comprehension'):
        decisions.append(dict(parameter=name,current='unknown',decision='NOT IDENTIFIABLE',evidence=full_evidence+'；不填入合成概率'))
    decisions += [dict(parameter='legacy_economy_income',current=0,decision='KEEP',evidence='Legacy 单独陈列/里程碑，0 EXP/Bond/砂；本轮未 reconcile 或授予资产'),
                  dict(parameter='audit_receipt_lazy_write',current='disabled in audit only',decision='ADJUST',evidence='grant.actions 原有可选 save_displays 被审计进程禁用；只校验现存凭据，不制造供给')]
    (DATA/'r1.4-decisions.json').write_text(json.dumps(decisions,ensure_ascii=False,indent=2)+'\n')
    summary={k:sum(d['decision']==k for d in decisions) for k in ('KEEP','ADJUST','MONITOR','NOT IDENTIFIABLE')}
    save('r1.4-recommendations.md',f'''
# MY MAKINA R1.4 参数决策与 Owner Review 提案

本轮完成审计和调整提案，**没有任何生产数值变更**。参数台账共 {len(decisions)} 项：`{text(summary)}`。KEEP 表示保持已验证契约；MONITOR 表示现有数值可继续观察但未证明最优；NOT IDENTIFIABLE 表示当前数据无法回答；ADJUST 在本轮只涉及审计口径/来源修复，不代表已批准改生产。

## 建议优先级

1. **ADJUST：先统一分析配置。** 当前商店 9 件/2,180，旧货架 7 件/940；当前主动替换上限为 plan 的每周 2 次。审计脚本已对齐运行时目录和 compose，旧报告保留为历史而非当前价格证据。
2. **MONITOR：先确认正常展示合约的覆盖，再评审供给。** 当前供给统计详见人口报告；没有动作不能解释成老玩家目标耗尽。本轮未生成批次，也未补写凭据。若 Owner 希望下一轮修复读取副作用或增加只读可观测性，应另行评审；本轮不改运行逻辑。
3. **MONITOR：成长曲线和九件价格不立即调整。** 连续合法满档 Lv30 最早 85 周、全购最早 28 周。数学长线不等于玩家能稳定满档，也不等于价格体验合适。
4. **KEEP：Legacy 不发 Journey 资产。** 历史资历承接不制造探索/PB/皇冠晋级事件。35 阈值逐项使用确认下限，不因成熟样本提高早期要求。
5. **NOT IDENTIFIABLE：不能宣告已通过面向全体开放的行为平衡验收。** 真实接受率、成熟完成率、购买意愿和用户理解仍有证据缺口；开放范围由 Owner Review 决定。

## 分群影响与观察门槛

{table(['群体','当前能证明的影响','仍不能证明'],[
('新手','保留早期 Legacy 目标及当前价格；0 余额时最便宜 60 砂，固定 T1 最早6周/T5最早1周','规模低不等于新手；首次体验/实际到达时长未知'),
('轻度','固定 T1 每有效周10砂；全店须218有效周；回归无自动扣资产','实际每周活跃/任务完成概率未知'),
('普通','固定T2/T3周收入20/35砂，整店109/63有效周','不能把现有总体均值视作普通玩家'),
('活跃','合法T4/T5周收入55/80砂，全店40/28周；52周满档购后余1980','真实可持续满档比例未知'),
('资深','历史收藏按35项阈值陈列；Legacy不改变经济收入','未来探索/皇冠补充和候选枯竭差异未知'),
('回归','2/4/12周间隔的数学收入边界已单列；没有假设回归概率','实际离线间隔与回归任务接受率未知')])}

继续观察应通过现有正常请求产生数据，不补造用户、任务、成绩或第二个 Bot。隐私发布至少每组 10 个独立玩家；这是披露门槛，不是统计充分性保证。任务率需覆盖已过24小时宽限的至少4个上海周，记录成熟接受分母、系统失效、Unknown、主动放弃和右删失；在可发布基础上再给置信区间，不能拿任务条数替代玩家数。长期26/52周预测还需观察目标补给、替换与跨周续用，不仅看首周。

采购偏好需足够独立购买者及未购买但已经可负担的人群；等不到这些证据时价格结论维持 MONITOR。新玩家体验、双轨理解属于行为/反馈证据，本轮没有这种材料，维持 NOT IDENTIFIABLE。

## 逐参数台账

{table(['参数','当前值','结论','量化依据/限制'],[(d['parameter'],d['current'],d['decision'],d['evidence']) for d in decisions])}

该台账覆盖 rules 与 plan 的全部叶子字段、9 件商品价格、44 项 Journey 阈值、35 项 Legacy 阈值及关键不可识别参数。配置版本/显示名称等非数值字段也保留，便于确认没有遗漏。机器可读版为 `reports/makina/r1.4/r1.4-decisions.json`。

生产调整需 Owner Review 后单独授权实施；本轮交付不等于参数批准或全量开放批准。
''')
    save('r1.4-audit-methodology.md',f'''
# MY MAKINA R1.4 审计方法与复算

## 运行边界

源码工作区 `/var/tmp/taiko-bot-makina-r0-r1`，属于 `/home/sigaer/taiko-bot` 的现有候选 worktree；保留主工作区已有修改。本轮基线 e9b9912，生产0.35.0。运行脚本只有审计 helper 加入 sys.path，产品模块来自 `/opt/taiko-bot/releases/0.35.0/lib/python3.11/site-packages`。

```sh
cd /var/tmp/taiko-bot-makina-r0-r1
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_dev.sh \\
  /opt/taiko-bot/current/bin/python -I -B scripts/makina/population_balance_audit.py \\
  --output /var/tmp/taiko-bot-makina-r0-r1/reports/makina/r1.4
```

复算会读取当时的实时数据，不能承诺字节相同；原始逐玩家输入因隐私要求不保存。当前报告保留扫描窗口、安装版本、配置 SHA、公共曲库 revision 和代码版本，可重复执行相同方法。

现有包装使用全局任务锁，development.slice，MemoryHigh 2GiB、MemoryMax 3GiB、SwapMax 256MiB、CPUQuota 200%、4小时上限；审计自身最长3小时。遇停止信号在本账号释放租约后结束并标记不完整，不能把部分覆盖称全量。没有第二个 Bot、模拟 QQ、练习室、同步请求或业务写入。

## 身份与授权

MySQL connection 设置 SESSION TRANSACTION READ ONLY；绑定枚举在一致性只读事务中 `SELECT DISTINCT qq`，**没有 LIMIT**，按哈希顺序扫描全部当前 principal。principal/账号身份只在内存中用于现有 authority 和去重，禁止输出。

每个 principal 调用 TinfoHostProvider.native_binding，然后 NativeReader.grant，通过 PublicationStore(read_only=True) shared lease。拒绝 u0/merge topology、来源或账号不匹配、对象/receipt/指纹错误；取得前、读取时和租约退出时重新验证。只有最后一个验证也成功才合入总体。失败不切换副账号、不读合并物化数据、不回退旧 userdata 文件。

读取成绩使用安装版 legacy_snapshot/legacy_metrics，正向成绩不按当前 shelf 过滤；无完整清单凭据，所以所有成绩/曲数/皇冠都保留 lower_bound/unavailable。活动使用同一 grant、完整计数校验和秒级源时间；日期缺失不作为零游玩。当前源只能证明最后可见日期，完整活动频率不可识别。

## 只读保护

SQLite 全部 URI `mode=ro`、`PRAGMA query_only=ON`、只读 BEGIN；不使用 Ledger.transaction、GrowthEngine、catch_up、Legacy reconcile、plan_refresh.refresh 或 BatchStore.deliver。Makina 全表统计在同一个 SQLite 读快照完成。

发现 grant.actions 既有路径会调用 save_displays，审计上下文将该可选函数替换成不写的函数，并保留 read_display 与 action_status 的全部原始检查；缺少现成凭据即不可用，不生成内存假凭据。BatchStore 的事务在审计上下文也固定成只读，并拒绝 create/非read调用。此覆盖只存在于独立分析进程，未改安装包或服务配置。

Python 审计钩子拒绝输出目录以外的写 open、mkdir、rename、remove、link 等，拒绝非 mode=ro 的 SQLite 连接。Publication共享内核锁允许正常使用。MySQL只读和SQLite自身只读保护与文件钩子叠加。只读生产分析不是合成 QA；QA 单独在已有 vault 中用合成输入执行。

## 聚合与披露

总体数、失败原因和分布都有明确分母。每个真实统计格子至少十个独立玩家；不足时抑制，必要时抑制配对的大格子。含小格子的多维交叉表整表抑制；Makina 总体不足十人则整个业务统计块抑制，不输出其中的资产和零计数。分位数为线性插值 P10/P25/P50/P75/P90，不给个人最大值。模拟到达时间保留右删失，采用含删失者的最近秩，不仅统计已达者。

没有输出 QQ、player ID、Publication ID/fingerprint、绑定凭据、逐玩家行、原始成绩或个人排名。公共曲库 SHA 与配置 SHA 用于版本识别，不是用户/Publication 指纹。

## 模拟和证据标签

真实数据：完整枚举、授权可读账号、正向收藏、当前可用展示合约、Makina账本（仅够大时发布）。

可信下限：收藏数量与日期覆盖。未确认不是失败、未知不是零。

条件算术：档位累计奖励、等级最低周数、商店固定档购买力。

模型假设：零新增事件、可见周下限节奏、每周合法全完成、等价目标持续补给；全部显式标记，不拟合虚构概率。

不可识别：完整游玩会话、未来推荐补充、少样本实际任务率/购买偏好/等级耗时以及因果分群结论。

## 文件与定向验证

脚本按身份/隐私保护、成绩活动、推荐供给、账本和模拟拆分。`scripts/makina/build_r14_reports.py` 只读取聚合 JSON，生成三份报告、方法文档及逐参数台账，不接触生产数据。

```sh
bash scripts/makina/qa.sh audit
```

定向验证覆盖小样本/互补抑制、SQLite拒绝写入、禁用展示凭据创建、同步时间与Hiroba抓取时间不计作游玩、未来时间拒绝、九件目录与价格总和、等级/购买数学边界。验证结果及最终服务状态见 `reports/makina/r1.4/r1.4-verification.json` 和 [验证记录](r1.4-validation.md)；不启动产品体验测试、不全量重跑与审计无关的测试。
''')
    print(json.dumps(dict(reports=4,parameters=len(decisions),decisions=summary),ensure_ascii=False))

if __name__=='__main__':
    main()
