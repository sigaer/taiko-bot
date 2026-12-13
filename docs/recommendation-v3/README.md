# 国行综合提分推荐 V3 · Shadow

**结论为暂缓上线。** [时间留出验收](validation.md)显示，正式计算器逐例一致，但入选目标概率偏高，实际回放收益低于 V2。V2 仍是生产推荐，没有改生产配置或部署。本分支提供离线对照、默认关闭的后台计算与受限的候选预览。没有启用真实试点，也没有修改 Viewer。

## WP0 资产、调用链与使用边界

冻结基线为 Bot `7b35db8fab492817b84970a8e7d275b2f43fdd8d`，安装版 0.47.0 和源码的 `overall_rating_recommendation.py` SHA-256 同为 `2d333f1c91c5ed509e8fdc230d3ac71c808021a20a76dedffa1f24b6b82c2cce`。中心端加载 Core 0.1.1。Agent 独立提交 [4435ef3](https://github.com/sigaer/taiko-agent/tree/4435ef37f335e9d8c53673c4e05453046942e1fe/recommendation-v3)，详见[资产核查](https://github.com/sigaer/taiko-agent/blob/4435ef37f335e9d8c53673c4e05453046942e1fe/recommendation-v3/AUDIT.md)。以下“生产使用”限于综合 V2 真实入口。

| 资产及入口 | 已有结果与制品 | 综合 V2 生产使用 | V3 处理 |
|---|---|---|---|
| runtime/player/recommendation → dimension_rec → overall_rating_recommendation | 判定精度三个档位的首个正收益，基于正式加权 Top20 | 是 | 冻结完整输出，单独比较 |
| Core score.v2、rating.v2、chart.identity | 版本归并、正式综合与六维、满分高段归一化，published CSV | 是，六维未参与综合选曲 | 重用原公式、同版本中心 profile 和完整满分参照 |
| dimension_recommendation、specialist_p2_profile | 按参考精度和不可率计算维度负担 | 独立维度及专项入口 | 沿用六维名称，按参考表现投影需求 |
| recommendation_pilot/v2_prediction_r18、v2_neighbors、scoring_r18 | 独立曲族 PB 邻域和滚打参考，已有回放 | 否 | 复用特征、近邻、20 IPS 和上限，新增趋势与首次挑战 |
| R4.2、R4.4 | 真实回放与 Shadow 评审、私有交接、部分 LFS 指针 | 否 | 复用截止时间、本人排除、独立账户、经验分位与反例。旧成功率不可移植 |
| R5 Calibration 513 → agent_intake_r15 | 743 张导出，旧 R1.4 校验 467 张修订，R1.5 接入 743 张逻辑身份 | 旧试点，非综合入口 | 保留统计语义。旧 V1 单中心、估计定数映射、缺置信区间和覆盖率，不能作为正式 V2 个人概率 |
| R1.7.2 本地聚合、R3/MAKINA | 本地多账号与单人分数证据、不同推荐批次及反馈状态 | 否 | 复用读取设计、计数校验与现有结构索引，不改批次、偏好和 Publication |
| 当前预览与后台 | 仅有本分支实现、离线候选和测试 | 否 | 只有受信任清单且账号分折匹配时允许消费 |

```mermaid
flowchart LR
  A[已提交历史对象] --> B[校验来源、账号、时间、增量链]
  C[Wahlap 鬼里及定数、计分线、结构索引] --> D[冻结曲库与版本组]
  B --> E[正式 Rating 与六维]
  D --> E
  E --> F[匿名参考折]
  F -->|显式导出| G[Agent 群体分布]
  B --> H[目标折同谱与相似谱]
  G -->|校验制品| H
  H --> I[冻结个人预测及各档目标]
  I -->|后续有游玩证据的标签| J[Agent 概率校准]
  E --> K[V2 原样输出]
  I --> L[Core 单谱及联合重算]
  J -->|版本及 SHA 校验| L
  L --> M[风险调整与逐项选曲]
  M --> N[Shadow 与 Owner 对照]
  K --> N
  M --> O[授权预览与独立反馈]
  O -->|核实成绩后另行导出| J
```

## WP1 证据契约

[contracts.py](../../taiko_bot/recommendation_v3/contracts.py) 定义并校验私有 `recommendation-evidence/3`。每条记录继承信封内的版本、来源和可信度定义，`evidenceId` 绑定完整行与信封。排名后的单条记录应连同信封保存。禁止把私有对照文件作为 Viewer 结果或公开模型发布。

| 分组 | 字段和缺失语义 |
|---|---|
| 决策 | asOf 为 Unix 秒，snapshot、historyHash、feedbackHash、catalog、sources、models 为内容摘要，referenceFold、trainedBefore、policy、core、rating 和 provenance 标明口径 |
| 个人 | currentScore 是当前可见的历史最高分。没有逐局分数时不推断最近一局。prediction 内含 bestScore、recentChanges、observedIntervals、axes、axisTrend、similarCount、similarMedian、similarIQR、uncertainty 和 confidence。趋势不足留空 |
| 谱面 | key 为实际 ID 和难度，family 为规范 ID 和难度。chart 包括定数、星级、定数和计分投影 revision、索引 tjaHash、tjaComplete 和 featureVersion。未证明每个历史时刻使用同版 TJA |
| 群体 | cohort 为空代表未匹配或未过门槛。保留 rating、style、radius、n、groupAccounts、coverage、五分位点和中位数 95% 区间。position 是具体目标所在的分位区间上界 |
| 目标 | targets 含 score、margin、scenario、rating、probability、support、expected、risk 和 utility。未知概率及期望留空。main、stable、stretch 指向实际场景。单首 rating 含前后综合及单曲 Rating、排名、挤出项、gain。marginal 相对已选曲全部达标的状态 |
| 模型 | `v3-manifest/1` 固定同一 catalogHash、过期时间、两份 `v3-model/1` 文件 SHA-256。校准模型另绑定群体文件摘要。Bot 校验清单外部审批摘要、折、来源、版本、时间、分位、区间、单调性、人数与分母 |

## WP2 和 WP3 个人及群体预测

[personal.py](../../taiko_bot/recommendation_v3/personal.py) 使用体力、手速、爆发、精度、节奏和复合。个人六维取正式加权前 20，需求用同一玩家参考精度和不可率试算。最不利差距与平均差距参与有界分数修正。重打看本谱 PB、最近可观测变化与同难度独立曲族。首次挑战另取同课程至少 20 个训练曲族和 6 个近邻。局部四分位距与近期变化幅度是分差尺度，不能解释为统计区间。

Bot 只读取 Agent 导出的聚合制品。在同能力结构内查询最近半分中心，半径记录实际扩展宽度。先验门槛为至少 10 人、覆盖率至少 10%、中位数区间跨度至多 150,000。至少两个本人变化区间时不修正，其他情况群体影响上限为重打 2,000、首次 5,000。预测减目标的分差按新谱、旧累计 1～3 次、至少 4 次分别校准。每箱至少 30 个标签、10 个账号，支持范围外不外推。

## WP4 和 WP5 选曲与收益

- 以官方 Song API 的国行在架及难度为准，沿用 reconciled_stars 和 V2 版本组。曲库投影缺失、同谱计分行冲突、总物量不符等不参与试算。已玩但未形成正式单曲 Rating 的有效记录仍保留个人证据。低于 760,000 的 PB 需要同谱真实过关计数。所有目标至少 760,000。
- 分档和个人预测共同生成具体目标。判定按实际音符和初项分向上取可实现组合。优先复用可对账的本人滚打，再取公开计分线 20 IPS 场景。收益是该判定情形下的正式结果，同分不同判定可能产生不同收益。
- 先排除没有正收益的目标。已知概率的初筛门槛为首次 0.50、重打 0.30。普通目标最多高于预测 5,000，低可信时最多 1,000。额外挑战另列。没有概率时，只有未超过本人预测的旧谱可降为次级建议。
- 每轮基于已选场景重算加权 Top20，按边际增益乘以概率减去证据风险。高、中、低风险扣减比例分别为高可信 0、中可信 0.06、低可信 0.18。维度、难度重复和最近反馈只影响顺序。无 B20 配额。上述数字均为候选参数，未通过上线验收。

## WP6 试点与反馈

中心端入口为 `推荐歌曲 试点 V3 [1～20]`，默认 5 首。历史取同一授权读取视图内最近五次已验证快照。会话内可用 `推荐歌曲 试点 V3 反馈 会话 序号 想试试`，也支持 `调整 目标分数`、`不想练`、`已尝试`。下一次预览按独立成绩计数与时间核对 RESULT，保存预测、分差、达标、概率及当时收益。反馈绑定请求者与成绩账号，14 天观察，7 天用于偏好，创建新会话时清理 90 天前数据。私有 SQLite 与模型分开。feedback_export 只导出已核实、同模型同谱同计数去重的标签，需另行离线审核，不能直接改变正式概率。

未设置任何生产开关。候选入口还要求现有试点开关、`TAIKO_V3_REVIEWERS`、`TAIKO_V3_BUNDLE`、`TAIKO_V3_APPROVED_SHA256` 与制品对应的 `TAIKO_V3_STRUCTURE`。后台另有 `TAIKO_V3_SHADOW` 显式开关，仅允许名单内本人查询。后台最多一个计算，忙时跳过，重验 V2 输入和返回结果。后台不额外读历史，只用请求当前快照，产出私有对照，不生成反馈或送达。历史回放和显式预览使用额外历史。缺包、错折、失效或曲库变更均不切换生产。Viewer 未接入，未新增接口。
