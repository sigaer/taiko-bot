# BOT-R1.1 候选：六维匹配与 Cohort 校准

状态：候选实现与合成对照；**未证明真实推荐效果改善，生产默认仍为 M0**。算法批次没有读取真实玩家成绩；后续按 Owner 明确授权新增私有真实谱面评审，见 [评审入口](owner-review.md)。没有改写成绩、部署、Release、Rating 公式或 Viewer 修改。

基于 `candidate/bot-r0-r1-cohort` 的 `67f0e5af6a6c2b4c4ca450f5e0121d9541e1465c`。开始及提交前核对远端 main 仍为 `ed03eb65f177e93abcf964d1fe76f8f50b14b4d2`。新分支 `candidate/bot-r1-algorithm-optimization`。原始 [42 例 M0 Golden](../recommendation-pilot/m0-golden.json) 原字节保留，SHA-256 `9a831ac3fdd3db07a0b2544d658c18c59c2b1aa753d38ff6de31b475f848e730`；Core、旧 `models.py` 和旧实验报告未修改。

## 定向发现与算法

调用链为 Bot 已授权入口 → center score_calculator → Core candidates；正式冲分/皇冠使用原 target_recommend。候选召回、曲库可用性、已完成目标过滤、best20 排除和原 strict/loose 配额保留。本批优化边界为该候选集，不重新扫描曲库寻找更大的召回池。

| 检查 | M0 事实 | R1.1 处理 |
|---|---|---|
| 玩家六维与谱面尺度 | 玩家体力/速度/节奏/复合为 `sqrt(AI * raw * 15.5/100)`；谱面指标为 raw。大歌力/精度也不能直接等同谱面 M | 复用 Core `required_dims_for_target_accuracy`，以 best20 实得精度中位数计算同语义需求；与 best20 实得六维中位数比较 |
| best20 | 按当前选定 basis 取20；原版谱面指标中位数是参考 | 保留 basis，按现有权威家族映射去重参考；至少10张有效参考，缺维度不填0；这不是修改 Rating 的 duplicateHandling |
| score_dev | 玩家维度与谱面 raw 中位数直接相减 | 新模块不使用该混尺度差值 |
| balance_score | 升序中的负 `score_dev` 项会偏好较大的绝对差 | 新版按证据状态、匹配档、群体区间关系、focus 距离、最吃力维度排序，无总分混加 |
| 方向 | 绝对偏差不能区别高需求与低能力 | 六维需求/实绩比越大表示负荷越高；容量增加不能变差；保留逐维数值 |
| strict / loose | 原 raw 区间为 `[0.9,1.05]`；未玩容差 `absdev<=0.1` | 原标签/候选组不变；新的语义匹配档单列，不冒充旧 strict |
| 新匹配档 | 无 | 最大需求比≤1.05且focus≥.90为 matched；focus<.90为 lighter；最大比≤1.15为 bounded-gap；其余 over-demand。这些是待验实验阈值，不是可达门槛 |
| 已玩/未玩 | 沿用原候选召回 | 未玩可计算谱面负荷；无 PB 不能造冲分目标；可由独立探索 evaluator 评价 |

六维参考是已观察到的实绩比较，不是六维 Rating 的替代实现，也不是目标成功预测。逐维中位数组合未必对应某一次实际演奏；源召回遗漏、偏科画像和小样本均是限制。

## 同输入实验

新命名仅属于 `R1.1`，旧试点 M1/M2/M3 含义不变。

| 模型 | 行为 |
|---|---|
| M0 | 原候选、排序、正式目标保持不变 |
| M1 | 语义六维匹配 + 可靠 Cohort 参考重排 |
| M2 | 同候选同序，个人估计支持的目标校准 |
| M3 | M1 + M2 |

先验证 canonical identity、chartRevision/sourceHash、catalogRevision、Rating/scoreDefinition、snapshotRevision、唯一映射和有效样本；再运行专用 evaluator。无有效证据的行逐字段、原位置回退 M0。只在原 strict/loose、played/unplayed、target 类型组内交换已验证行。

排序不作50/50加权：Ready-Now 优先，其次六维负荷档；群体区间只是参考关系，不是个人能力判断。同证据档内部以歌曲家族和难度多样性破同质聚集；最终 A 卡片按家族去重。对照数组不删除未验证行，避免以去重之名改变其 M0 输出。

### 目标

复用既有 Core 估计器的 stable/PB 语义及专用充分性门槛，不训练独立预测器。当前集成仅接受已验证的决策时证据对象；合成案例显式提供模拟估计，不声称那些数值由真实估计器预测。

- Daily：当前 PB 以上、原目标与个人 stable 支持范围内的练习点；仅当群体 Q75 高于个人 PB 时才用它收紧可选步长。个人 PB 已高于 Q75 时不据此降级能力。
- Progress：个人 stable/PB 和既有2% bounded-stretch 范围内的里程碑，可高于过低的原始目标，但不修改正式目标。
- Stretch：不高于个人 PB 估计上界的挑战里程碑；不代表近期可达，也不自动进入 A。

Daily 成为本次主动作前重新计算 targetHash、重新通过 score evaluator；原始 target_score / originalAction 保留。缺 PB、估计来源/样本/时效、合法计分上界或无正向空间则不产生点；不拿 PB+1 凑目标。FC/DF 不运行冲分校准。预测 stable/PB 来源于个人可比谱面记录，不是近期同谱演奏分布；群体横截面 PB 也不是下次成绩。数值里程碑不是必然可实现的判定组合或正式皇冠线。

## 直接复用既有 A 契约

权威文件为 taiko-viewer 文档提交 `8bc37c36f06d3a13434a5b51f9ce255790492cd5`，本机经干净工作树 `8bc37c36f06d3a13434a5b51f9ce255790492cd5` 读取：

- [priority-actionability-contract.md](https://github.com/sigaer/taiko-viewer/blob/8bc37c36f06d3a13434a5b51f9ce255790492cd5/docs/batch4/priority-actionability-contract.md)
- [recommendation-intent-contract.md](https://github.com/sigaer/taiko-viewer/blob/8bc37c36f06d3a13434a5b51f9ce255790492cd5/docs/batch4/recommendation-intent-contract.md)
- [type-specific-evaluation.md](https://github.com/sigaer/taiko-viewer/blob/8bc37c36f06d3a13434a5b51f9ce255790492cd5/docs/batch4/type-specific-evaluation.md)
- [acceptance-criteria.md](https://github.com/sigaer/taiko-viewer/blob/8bc37c36f06d3a13434a5b51f9ce255790492cd5/docs/batch4/acceptance-criteria.md)

本批 Python adapter 实施这些既有门槛，不新建另一份 A 定义。A=Priority；当前动作的专用证据支持 Ready-Now，不保证成功。Reasonable-Stretch 必须具备完整语义且差距有界。缺项/过期/不支持为 Not-Actionable。

冲分需要 Rating总体行数≥20 **且**目标预测邻居充分、注册 Core 来源、reliability≥.6、30日内的版本化输入。FC/DF 使用最近可识别同次演奏证据，聚合计数和快照不可替代。专项支持明确用户focus + 已验证维度 + 注册 score load-fit；未注册短板推断拒收。兴趣探索只作 D，不计 A；水平匹配探索需完整覆盖及独立 load-fit。Challenge 专用 evaluator 尚未注册，保持未知，不把高星曲改名为任务。

最终每页、歌曲去重后 `R >= ceil(N/2)`、只含 near_term ready/stretch，允许空组；空组比率为null。70%仅内部优化目标，本批不以它描述成功率。所有有独立充分证据的类型均可进入 A，没有“近期同谱进步”的统一条件。

## Bot 使用与反馈

仅既有管理员 opt-in `TAIKO_RECOMMENDATION_PILOT=1`，中心 Bot 授权入口：

```text
推荐歌曲 试点 R1.1 M3 综合
推荐歌曲 试点 R1.1 M2 冲分 紫雅
推荐歌曲 试点 R1.1 M1 专项 体力
推荐歌曲 试点 R1.1 M3 皇冠 FC
推荐歌曲 试点 R1.1 M1 自由探索 第2页
推荐歌曲 反馈 <会话> <序号> 想试试
```

五类反馈原样支持；事件新增 experimentVersion、suggestedTarget、targetHash，防止新旧模型编号混用。不存 PB/原始历史、不更新能力画像；“想试试”仍只是兴趣，不充当接受或游玩率。

**当前真实运行桥没有注册可验证的 Agent→Bot authority provider，所有真实 R1.1 请求精确回退 M0，A 组为空。**这是明确的接入限制；命令可用于对照和反馈，不应被描述为真实 Cohort 优化已经启用。合成调用可完整执行 M1–M3，不需要 Agent 重新开发。

## 评价与验收材料

[comparison.json](comparison.json) 为机器指标，[synthetic-boundaries.json](synthetic-boundaries.json) 保留原30个完整自动化边界案例（输入/全部模型输出/逐维诊断/精确SHA）。覆盖低中高Rating、偏科、过高/过低目标、家族、样本不足、Revision冲突、过期、皇冠独立证据及专项缺失。合成歌曲不能评价真实推荐质量，不要求人工审阅。

原185条评价不重新提交审阅；没有原始案例输入/输出的精确关联，故本轮复用评价条数为0，仅用既有21条目标展示、20条理由不清、4条HS反馈选择比较侧重。不改原 CSV。另行生成的真实歌曲评审仅保存在本机私有目录，不提交含成绩材料到 Git。

候选覆盖分母为同一次 M0 召回池，不是全曲库。高目标/低目标机器比例明确为合成估计边界代理，另留人工高低目标/合理性字段null。缺独立未来成绩/相关性/接受标签，MAE、Median AE、Precision@K、NDCG@K、实际接受率均null。结构通过和A占比不能证明模型预测改善；未证明改善前继续M0。

定向重放（现有 memory wrapper；不扫描生产曲库、不读用户成绩）：

```bash
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 /opt/taiko-bot/current/bin/python -I \
  scripts/recommendation_pilot/run_qa.py --optimization-only
```

真实制品剩余接入事项见 [cohort-contract-todo.md](cohort-contract-todo.md)。测试结果与实测差异见 [validation.md](validation.md)。
