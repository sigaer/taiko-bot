# R2.3 冻结推荐证据交接

详情沿用已有 GET 路由、服务 Token、HTTPS 和 ViewerReadGrant。调用方读取 current 后，针对当前展示的 batchId、actionId 请求详情，并发送 `Accept: application/vnd.taiko.portfolio-action.v2+json`。成功响应使用相同媒体类型及整数 `schemaVersion: 2`。原有通用 JSON 客户端继续取得 Action v1。current 始终使用 Snapshot v1。新版 Viewer 收到 v1 详情或未知字段会拒绝展示。Bot 与 Viewer 可分别升级。

- [严格 Action v2 Schema](recommendation-portfolio-action-v2.schema.json)
- [16 项合成 Snapshot v1](snapshot.example.json)
- 完整单曲响应：[PB](pb.example.json)、[FLAG](flag.example.json)、[专项](specialist.example.json)、[皇冠](crown.example.json)
- [独立验证与真实批次对照](validation.md)

示例的歌曲、分数、账号上下文和版本标识均为合成输入。可在隔离 QA 中运行 `scripts/recommendation_pilot/viewer_evidence_contract.py` 重现。

## 身份与冻结版本

`card`、`reason`、`confidence`、`summary`、`lifecycle`、`weakDimensions` 和原 `evidenceDetails` 复用 R2.2 投影。详情在一次只读 SQLite 事务中选择当前可见动作、对应谱面的基线记录、模型版本和来源版本。服务授权和原生读租约仍在读取前后复验。详情携带冻结 Publication 与 fingerprint。Viewer 对照前后两次 current，验证批次、完整卡片（含 actionId 和 chartId）、Publication、fingerprint 及 evidenceRevision。

`evidenceRevision` 是冻结材料的证据格式版本、catalogRevision 和 cohortRevision 三元组。新批次在原冻结事务内记录它。R2.2 批次的同一三元组可由已有冻结行直接读取并赋予格式 1，无需迁移。已存三元组发生冲突时拒绝读取。模型版本取自同一行的 `modelVersions[module]`。每次展开只读取该行；实时群体文件、解析索引和推荐生成器均不在读取链路内。

## 字段口径

每个新增事实都带有固定 `source`、`status` 和 `value`。Schema 按模块约束必需键、来源、值类型、枚举、对象内字段和缺失状态。默认折叠卡片只有原摘要。原字段也按来源展示，目标、分差来自冻结动作，说明与置信度来自对应模块的冻结解释。

| 模块 | 字段 | 冻结来源及含义 |
| --- | --- | --- |
| PB | card.currentScore、target、challenge、scoreGap；challengeGap | 当前 PB、稳定和可选挑战目标均来自原动作。Bot 在同一动作上取两个目标各自与当前 PB 的分差。 |
| PB | stableEstimate、pbEstimate、v2StableEstimate、v2PbEstimate | 分别取 models.V1/V2 的 stable 与 pb，单位为分。模型可以只提供 PB 预测。 |
| PB | stableSource、readiness、challengeReadiness、challengeModel、challengeEstimate | 稳定目标依据来自原决策，B4 分别核验稳定和挑战目标。新证据只有在目标值与本次决策吻合时记录挑战源模型，再读取该模型的 PB 估计。已人工保留的目标仅提供已有的核验依据。 |
| PB | personalResidual | **当前冻结谱面 PB 减 V1 原始 predictedPB**，单位为分。正数表示实绩高于估计，负数表示实绩低于估计，零表示相同。需要冻结基线 high_score 与卡片 PB 一致、存在模型估计且个人校准支持为 strong 或 supported。该数值衡量本谱当前差异。历史校准误差中位数另有统计口径。 |
| PB | cohort | 同谱、相近官方 Rating 的匿名 PB 分位数，规则见下节。scoreCeiling 与 referenceRollIPS 继承原计分设置。 |
| FLAG | observedRank、targetRank、scoreline、scorelineRevision | 已取得的徽章和下一档目标取自原动作证据。scoreline 是冻结官方分数线，revision 是 Core 已核验的该谱分数线元数据 SHA-256。 |
| FLAG | band、overallLoad、peakLoad、localLoad、completedBadges、readiness | 原 flagChallengeFit 的适配档、总体／峰值／局部负荷比、个人已完成相应等级的曲族数，以及原 B4 可达性等级。 |
| 专项 | dimension、stage、trainingMode、weakMatch、prerequisite | 原生 V2 六维是体力、手速、爆发、精度、节奏、复合。弱项匹配取决于冻结动作记录的弱项。复合巩固有本谱已达到复合需求的前提；直接实绩且使用原生需求的手速／爆发练习有 82% 的个人实绩门槛。 |
| 专项 | noteCount、tempoChanges、shortBursts、denseSections、mixedCoverage | 绑定谱面 ID、TJA 来源哈希的现有解析时间轴及固定区段统计。BPMCHANGE 计数排除 DELAY。旧动作可读取冻结混色覆盖率、已有固定格式的密集段数／短爆发组数；只取数值。没有保存的观测显示未提供。 |
| 专项 | load、demand、actual、loadBasis、stableCoverage | V2 技术负荷比、需求、实绩，以及本谱或相似谱依据。精度练习的稳定覆盖率来自训练时序模型。训练价值判断在训练建议和展开理由中单列。 |
| 皇冠 | attained、nextCrown、condition | Bot 读取本谱冻结 clear_cnt、full_combo_cnt、dondaful_combo_cnt 判断最高已取得状态；允许上位皇冠的独立计数。目标和完成条件分别区分通关、全连无不可、全良。未知计数保留未知，已取得状态与目标冲突则拒绝详情。 |
| 皇冠 | bestScore、okCount、missCount、support、gap、index | 仅本人该谱的冻结基线成绩与判定数，及原动作的专用 Core 评估／核验过的游玩记录。评估指数是模型指标。 |

## 可用性与群体披露

`available` 携带有类型的值。其余状态的 value 必须为 null。`missing` 表示对应冻结来源缺失或无法验证，`insufficient_sample` 表示披露门槛未达到，`low_confidence` 表示模型支持或聚合质量不足，`not_applicable` 用于没有挑战目标等情形。单一字段缺失可保留其他经核验的字段。

群体数据只接受已排除本人的 local-userdata 来源。每个账号对同谱贡献一个 PB，按相近 Rating 的既有权重取经验分布的 Q25、Q50、Q75；ESS 是有效样本量。只在独立账号数至少 5、ESS 至少 3 且不超过人数（容许浮点舍入）、分位数有序、冻结质量为 limited 或 strong 时披露。整组公开人数、ESS 和分位数一起放行或一起隐藏。群体记录列表、成员标识、相似账号明细、评分事件、私有路径、TJA 和音符数组均在投影之外。
