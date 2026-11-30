# BOT-R1.8 Cross-Model Recommendation Intelligence

本次以 `78de5c793b5161a4580c14fc97dc02ba0426e886` 为父提交，在原 `candidate/bot-r1-algorithm-optimization` 工作树集成 R1.8。原计划的 R1.7.4 节奏提取直接纳入本次；没有独立分支或已验收假设。

**工程候选已实现；真实 V2 接入尚未完成，不能宣称全部 R1.8 交付通过。** 当前指定代码中定位到的 V2 是 Rating 计算，不是独立推荐/PB 预测。缺失输出保持 unavailable；已向 Owner 请求实际入口位置。真实推荐验收仍为 Pending。

## 实际接口核查

|实现|现有入口|输出语义|
|---|---|---|
|V1 个人预测|`pb_prediction_r173.CorePBSession.predict` → `core/recommendation/estimator._estimate_with_profile`|stable、PB、35 IPS 模型上限、两种邻居数量、可靠性；目标及重复版本从容量和邻居排除|
|V1 普通推荐|`recommendation_support/score_calculator.compute_recommendations_from_records`|现有 Core 推荐；不改写为新预测器|
|V2 Rating|`runtime/player/center/taikob_v2.py` → `core/score/v2.py` / `core/rating/v2.py`|成绩到 Rating 及维度 TopN；没有 stable/PB 预测、邻居或推荐候选接口|
|Viewer 推荐|`server/services/account/recommendation-tool.ts`|调用 Bot offline 的现有 V1 推荐；不能冒充 V2 独立预测|

同时定向检查了源仓库、Core 工作区与相关推荐入口；没有扩展为全库审计。两名并行子代理均报告没有工具权限，未产生改动；Lead 接管实现和验证。

## 模块

- `cross_validation_r18.py`：统一 canonical ID、相同输入指纹、原始 PB 和 nullable 模型字段；对候选取并集。保留 both_agree / both_disagree / v1_only / v2_only / neither_valid。额外的 both_valid_incomparable 表示两者有效但缺少同语义分数，不能伪造一致。没有平均值。
- `rhythm_patterns_r18.py`：复用 Core `_split_courses`、`_build_measures` 和分支识别。按精确 Fraction 拍距识别 12/16/24，积分 BPM/DELAY 得到秒；保留全部音符、段、转换、混合长度、重复区间、局部熵和小节。3 个以上音符构成 continuous；延迟和长音符中断连续。分支和不支持的时序明确 Unknown。
- `personal_rhythm_r18.py`：Residual = ActualPB − PredictedPB。按普通16、连续12、连续24、12+24分组；报告未经调整的残差和匹配调整结果。匹配同难度、星级、计分上限、邻居数量档及密度/BPM/体力/速度/复合；目标歌曲家族整体排除。家族哈希固定 75/25 留出，不用同一批标签拟合和证明泛化。
- `target_selector_r18.py`：High / Medium / Low 顺序门控。High 需要独立模型在 stable 和 PB 上均一致、各模型个人质量、足够邻居，以及所选组合需要的 Cohort 和节奏证据。Medium 只选择可用模型给出的较保守 stable；Low 无执行数值。Q25→Q75 跨越需要独立个人预测与技术证据。群体分位数不产生个人目标。
- `pb_fusion_r18.py`：七种组合分别输出稳定和挑战 Top20；按证据等级、B4、提升空间排序，不加权，不拟合新 PB 模型。按歌曲家族去重，原 A 组比例检查不变。
- `pb_bot_r18.py`：仅显式试点入口。每次验证当前成绩/曲库绑定、B4 时效与目标后展示；无生产配置修改。

实验策略阈值：一致性差值不超过两模型较低 ceiling 的 1%；High 可靠性≥0.8、邻居≥6；基础个人证据可靠性≥0.6、邻居≥1；较充分群体参考 ESS≥30 且玩家数≥5。个人质量需至少5个匹配训练家族，中位绝对残差不超过 ceiling 的2%。节奏关联需至少5个训练家族、3个留出家族，各观察至少3个匹配对照家族。匹配 ceiling ±10%，其他主要特征 ±25%。这些是可审阅的保守策略，不是校准概率、最优权重或验证过的效果提升。

普通16分组要求存在连续16且没有连续12/24；其他组可重叠。原始 PB 样本不含可靠演奏次数，不能控制未观测的刷分次数；因此结果是横截面关联，不是因果短板或未来达成率。matched 样本不足时，不通过放宽阈值制造结论。

## 候选使用

```text
推荐歌曲 试点 R1.8 Full PB
推荐歌曲 试点 R1.8 V1 PB stable 2
推荐歌曲 试点 R1.8 V1V2C PB challenge 1
```

组合别名：V1、V2、V1V2、V1C、V2C、V1V2C、Full。入口仍需既有 `TAIKO_RECOMMENDATION_PILOT=1`，新增私有材料路径 `TAIKO_R18_PB_BUNDLE`。这只是候选配置说明，本次未设置任何生产环境变量、未部署。V2-only 没有真实输出时保持空列表；带 V2 的其他组合保留 V1 有效候选，同时标记缺失，不能用于宣称双模型效果。

## 复现

以下 Python 命令均须置于既有 `scripts/memory/run_qa.sh` 包装内执行。QA 使用合成数据；真实计算只读取已冻结私有报告、公共输入与明确映射的有限 TJA，不读取原始 userdata、DB 或网络。

```text
python -I scripts/recommendation_pilot/run_qa.py --r18-only
python -I scripts/recommendation_pilot/evaluate_r18.py --pb-report PRIVATE_R173/pb-comparison.json --cohort-report PRIVATE_R172/comparison.json --mapping DATA/songs/song_id2tjapath.json --tja-root ESE_ROOT --output NEW_PRIVATE_OUTPUT
python -I scripts/recommendation_pilot/validate_r18.py --report NEW_PRIVATE_OUTPUT/comparison.json --prior PRIVATE_R173/pb-comparison.json --qa PASSED_QA_EVIDENCE --tja-root ESE_ROOT
python -I scripts/recommendation_pilot/export_excel_r18.py --original PRIVATE_R173.xlsx --report NEW_PRIVATE_OUTPUT/comparison.json --output NEW_PRIVATE_OUTPUT/R18.xlsx
```

Excel 离线环境使用 openpyxl 3.1.5，不增加生产依赖。保留原20表，追加覆盖、M0–M3对照、交叉验证、全部目标、Top20、节奏残差、留出案例、NEKO局部、Owner Review。

真实 V2 接口定位后，通过独立适配器提供 `--v2-report`：顶层 `inputRevision` 必须与报告中的共享指纹一致，提供 `implementationSha256` 和以 canonical ID 为键的 `predictions`。每行需明确自身 `inputRevision`、`personalPB`、独立算法标识、可用状态、estimateSemantics 和真实支持的字段；不支持的字段为 null。必须保留原模型证据，不得把 V2 重标为 Core 来绕过 B4 注册要求。该接口是待接入契约，不代表 V2 已运行。

私有成果在 `/var/tmp/taiko-bot-r18-20261130/final/`。完整个人成绩、排名、Excel 与局部 TJA 结构不提交 Git。Git 仅提交通用实现、合成测试和匿名汇总。结果见 [validation.md](validation.md)。
