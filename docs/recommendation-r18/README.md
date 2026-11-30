# BOT-R1.8 Cross-Model Recommendation Intelligence

本次以 `78de5c793b5161a4580c14fc97dc02ba0426e886` 为父提交，在原 `candidate/bot-r1-algorithm-optimization` 工作树集成 R1.8。原计划的 R1.7.4 节奏提取直接纳入本次；没有独立分支或已验收假设。

**R1.8 集成候选已实现；Real Song Owner Review Pending。** 初次核查确认现有 V2 只有 Rating，没有推荐入口。Owner 随后明确授权“V2的推荐歌曲尚未实现，你可以参考V1的自行实现”，本候选据此新增独立 V2 个人 PB 模型。原 Rating、V1 预测及 M0/M1/M2/M3 保持原算法；按 Owner 最新要求，本次 V1/V2 的计分预测统一固定20次/秒，历史基线输出不重写。

## 实际接口核查

|实现|现有入口|输出语义|
|---|---|---|
|V1 个人预测|`pb_prediction_r173.CorePBSession.predict` → `core/recommendation/estimator._estimate_with_profile`|stable、PB、模型上限（原35 IPS，本次隔离重算20 IPS）、两种邻居数量、可靠性；目标及重复版本从容量和邻居排除|
|V1 普通推荐|`recommendation_support/score_calculator.compute_recommendations_from_records`|现有 Core 推荐；不改写为新预测器|
|V2 Rating|`runtime/player/center/taikob_v2.py` → `core/score/v2.py` / `core/rating/v2.py`|成绩到 Rating 及维度 TopN；没有 stable/PB 预测、邻居或推荐候选接口|
|新增 V2 推荐|`v2_prediction_r18.V2PBSession.predict`|独立 V2 特征近邻、跨谱面 PB 比率 Q25 稳定代理 / Q50 PB；固定家族留出；不调用 V1 预测|
|Viewer 推荐|`server/services/account/recommendation-tool.ts`|调用 Bot offline 的现有 V1 推荐；不能冒充 V2 独立预测|

同时定向检查了源仓库、Core 工作区与相关推荐入口；没有扩展为全库审计。两名并行子代理均报告没有工具权限，未产生改动；Lead 接管实现和验证。

## 模块

- `cross_validation_r18.py`：统一 canonical ID、相同输入指纹、原始 PB 和 nullable 模型字段；对候选取并集。保留 both_agree / both_disagree / v1_only / v2_only / neither_valid。额外的 both_valid_incomparable 表示两者有效但缺少同语义分数，不能伪造一致。没有平均值。
- `v2_prediction_r18.py`：读取既有 V2 定数与 stamina/handspeed/burst/complex/rhythm、音符数及计分元数据。只从训练歌曲族取同 course 近邻，按训练 IQR 标准化后的最大维度距离排序，不使用固定加权和。目标家族与重复版本排除；去重后至少20个训练家族、局部距离≤1、6–24个邻居。邻居 PB/20IPS ceiling 的最近秩 Q25 生成稳定代理，Q50 生成 PB 估计；向下取整到100分。该固定实验策略在真实回放前确定，未根据留出结果调参。
- `actionability_r18.py`：显式注册 `v2-local-pb/1`，调用同一 B4 检查实现。原公开 `actionability.evaluate` 仍仅注册 Core；原阈值、默认行为及历史80个动作结果不变。没有把 V2 改名为 Core。
- `rhythm_patterns_r18.py`：复用 Core `_split_courses`、`_build_measures` 和分支识别。按精确 Fraction 拍距识别 12/16/24，积分 BPM/DELAY 得到秒；保留全部音符、段、转换、混合长度、重复区间、局部熵和小节。3 个以上音符构成 continuous；延迟和长音符中断连续。分支和不支持的时序明确 Unknown。
- `personal_rhythm_r18.py`：Residual = ActualPB − PredictedPB。按普通16、连续12、连续24、12+24分组；报告未经调整的残差和匹配调整结果。按 Owner 修订，个人残差匹配不限制课程与星级；保留计分上限、邻居数量档及密度/BPM/体力/速度/复合控制；目标歌曲家族整体排除。家族哈希固定 75/25 分割。V2 所有预测只用 train 家族标签；四种残差画像分别按 V1/V2 输出计算。V1 是 leave-target-out，其他留出家族仍可能进入其预测容量，故 V1 残差不作为严格训练隔离的泛化证据。Full 的个人匹配要求两模型画像均支持，任一 Unknown 不升级为 High。
- `target_selector_r18.py`：High / Medium / Low 顺序门控。High 需要独立模型在 stable 和 PB 上均一致、各模型个人质量、足够邻居，以及所选组合需要的 Cohort 和节奏证据。Medium 只选择可用模型给出的较保守 stable；Low 无执行数值。Q25→Q75 跨越需要独立个人预测与技术证据。群体分位数不产生个人目标。
- `pb_fusion_r18.py`：七种组合分别输出稳定和挑战 Top20；按证据等级、B4、提升空间排序，不加权，不拟合融合分数。按歌曲家族去重，原 A 组比例检查不变。
- `pb_bot_r18.py`：仅显式试点入口。每次验证当前成绩/曲库绑定、B4 时效与目标后展示；无生产配置修改。

实验策略阈值：一致性差值不超过两模型较低 ceiling 的 1%；High 可靠性≥0.8、邻居≥6；基础个人证据可靠性≥0.6、邻居≥1；较充分群体参考 ESS≥30 且玩家数≥5。个人质量需至少5个匹配训练家族，中位绝对残差不超过 ceiling 的2%。节奏关联需至少5个训练家族、3个留出家族，各观察至少3个匹配对照家族。匹配 ceiling ±10%，其他主要特征 ±25%。这些是可审阅的保守策略，不是校准概率、最优权重或验证过的效果提升。

普通16分组要求存在连续16且没有连续12/24；其他组可重叠。原始 PB 样本不含可靠演奏次数，不能控制未观测的刷分次数；因此结果是横截面关联，不是因果短板或未来达成率。匹配规则变更明确记录；样本不足仍保持 Unknown，不把新增匹配本身当作泛化改善。

## 候选使用

```text
推荐歌曲 试点 R1.8 Full PB
推荐歌曲 试点 R1.8 V1 PB stable 2
推荐歌曲 试点 R1.8 V1V2C PB challenge 1
```

组合别名：V1、V2、V1V2、V1C、V2C、V1V2C、Full。入口仍需既有 `TAIKO_RECOMMENDATION_PILOT=1`，新增私有材料路径 `TAIKO_R18_PB_BUNDLE`。这只是候选配置说明，本次未设置任何生产环境变量、未部署。当前 V2-only 有独立真实输出；任一模型缺失仍保留另一模型有效候选。材料同时绑定 `constants_id_v2.csv` 的当前字节哈希，数据变化时拒绝旧结果。

## 复现

以下 Python 命令均须置于既有 `scripts/memory/run_qa.sh` 包装内执行。QA 使用合成数据。V1重算只读既定玩家的不可变 Publication，并核验原始字节哈希及观察时间，不复制原始成绩。后续融合只读衍生预测、冻结 Cohort、公共输入与明确映射的有限 TJA；不访问 DB 或网络。

```text
python -I scripts/recommendation_pilot/run_qa.py --r18-only
python -I scripts/recommendation_pilot/predict_v1_r18.py --pb-report PRIVATE_R173/pb-comparison.json --center DATA --output PRIVATE_V1_20IPS
python -I scripts/recommendation_pilot/evaluate_r18.py --v1-report PRIVATE_V1_20IPS/predictions.json --pb-report PRIVATE_R173/pb-comparison.json --cohort-report PRIVATE_R172/comparison.json --mapping DATA/songs/song_id2tjapath.json --tja-root ESE_ROOT --v2-dataset DATA/songs/constants_id_v2.csv --rhythm-cache PRIVATE_PREVIOUS_R18/comparison.json --output NEW_PRIVATE_OUTPUT
python -I scripts/recommendation_pilot/validate_r18.py --v1-report PRIVATE_V1_20IPS/predictions.json --report NEW_PRIVATE_OUTPUT/comparison.json --prior PRIVATE_R173/pb-comparison.json --qa PASSED_QA_EVIDENCE --tja-root ESE_ROOT
python -I scripts/recommendation_pilot/export_excel_r18.py --original PRIVATE_R173.xlsx --report NEW_PRIVATE_OUTPUT/comparison.json --output NEW_PRIVATE_OUTPUT/R18.xlsx
```

Excel 离线环境使用 openpyxl 3.1.5，不增加生产依赖。按 Owner 最新要求，独立导出五张精简表：推荐Top20、重点歌曲对照、模型Top20比较、个人节奏画像、NEKO局部结构。删除哈希、完整JSON、门控日志和全量候选表等内部字段。原工作簿字节不变，完整证据保留在私有JSON与详细报告。历史M0–M3目标明确标注35IPS，不能与新20IPS结果混称同参数实验。

V2 的“stable”是跨谱面 PB 分布的保守代理，不是重复试打的稳定概率；没有演奏次数时不能声称已经校准稳定表现。可靠性 .6 / .8 是显式实验取值：至少12个近邻、最大距离≤0.5、比率 IQR≤0.05 才取 .8，其余合格局部样本取 .6。不能解释为60%/80%成功率。V1/V2 同分值单位下的协议比较仍有不同估计逻辑与训练成员，报告保留完整模型证据和分歧，不把“双模型”说成统计独立。

严格 V2 留出的所有家族标签均未进入 V2 训练。留出误差仅是冻结快照的描述；没有同分割 V1 重训练对照，不声称 V2 或 Full 泛化改善。V1节奏留出描述保存在 `v1LeaveChartOutResidual`，与严格 V2 `independentHoldout` 分开，重算数量见 validation.md。

私有成果在 `/var/tmp/taiko-bot-r18-all20-20261130/final/`。完整个人成绩、排名、Excel 与局部 TJA 结构不提交 Git。Git 仅提交通用实现、合成测试和匿名汇总。结果见 [validation.md](validation.md)。

个人残差匹配版本 `/2` 取消 course/star 相等条件，同时作用于节奏对照与历史预测残差质量检查。原 V1 的邻居算法与独立 V2 的同course近邻策略不改写；它们本身没有要求相同官方星级。

计分参数统一由 `scoring_r18.ROLL_SPEED_IPS = 20` 提供。上限为 `max_combo × initial_points + 100 × effective_roll_hits(20 IPS)`，气球与特殊气球沿用 Core 规则。这是模型计分尺度，不是个人能力或物理最高分。个人残差以此归一化，保留上限比值±10%的匹配条件。实际PB不会改写；若真实PB超过20IPS模型上限，其残差不作为合格样本。

V1在独立离线进程 `predict_v1_r18.py` 内建立20IPS历史样本和容量画像，并为stable/PB目标计算固定使用20IPS（不是把旧预测截到上限，也不是仅将秒速限制为≤20）。进程退出前恢复Core默认值；没有修改Core源文件、Rating公式或线上配置。旧Core字段名 `score_ceiling_35ips` 在该进程内承载20IPS数值，导出字段与说明明确为20IPS。V2以20IPS上限重建PB比率及目标。显式试点入口拒绝旧35IPS制品，防止误用历史结果。
