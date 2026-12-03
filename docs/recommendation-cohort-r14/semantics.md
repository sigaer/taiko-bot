# R1.4 原生 Cohort 查询语义

`cohort_query_r14.evaluate_native` 消费现有 `AgentSnapshot`，不改变 R1.2 的安全适配器。身份、Revision 和计分验证逐谱面执行；不再把缺少皇冠标签、CI 或覆盖率当作普通分数参考的全局关闭条件。

源码锁定到 Agent `1581c0fec9cdb995fc7fa31579897667b15bcc78`：

- [owner_reference.py](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/experiments/r4.4-shadow-integration-recommendation-validation/candidate_benchmark/owner_reference.py)：每个非目标账户选择截止时间之前最近的显式完整快照；同一时间出现不同内容的快照则排除该账户。相同 song/course 重复记录排除；核权重为 `1-(distance/bandwidth)^2`，只包含 `distance < bandwidth`。分位数为加权经验分布的逆函数，ESS 为 `sum(w)^2/sum(w^2)`。
- [replay.py 的 facts](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/experiments/r4.2-rating-matched-recommendation-benchmark/historical_replay/replay.py)：有效 PB 要求正整数分数与累计次数、判定击数一致及计分线存在。同一账户的 canonical 谱面冲突被排除，不做 max PB 合并。
- [diagnose.py](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/r5/calibration513/diagnose.py) 和 [run.py](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/r5/calibration513/run.py)：证明导出的 n、ESS、Q25/Q50/Q75 来自上述冻结 owner-peer-reference，同谱单位是国行 R3 总分。

每个账户只贡献一条可见 PB，不是每次演奏。缺行是没有导出的有效同谱证据，不是零分、未玩或失败。`range` 是选中账户快照观测时间的跨度，不是 PB 产生时间，也不是连续演奏窗口。代码明确只接受无时区本地时间，因此保留原始 `asOf`，不添加 UTC 或 Asia/Shanghai；绝对时效未知。宽组 64 个账户是另一抽样，不能作为同谱覆盖率分母。

发行版的字节 SHA-256 与解析后完整内容摘要同时绑定语义契约。替换谱面统计不能复用原契约。未知发行版不会自动启用。

## 分级与允许用途

| 级别 | 本版条件 | 用途 |
|---|---|---|
| Insufficient | 身份、Revision、计分或来源契约不通过；或 n < 5 / ESS < 3 | 不向推荐展示分布，精确回退对应基线 |
| Limited | 来源和谱面契约通过，达到最小样本门槛，但 CI、匹配总体覆盖率及时区未导出 | 原始中心的历史 PB 描述；个人 Rating 未匹配时只允许描述 |
| Limited，具备实验用途 | 额外满足 n ≥ 30、ESS ≥ 20、IQR ≤ 200,000，且 Rating 查询契约通过 | 独立排序证据和目标评估上下文；不独立产生或证明个人目标 |
| Sufficient | 本版原生制品不包含完整不确定性、覆盖率和时区证据，故不会输出此级别 | 等待可验证的补充制品；不伪造字段 |

这些是试点用途门槛，不是统计置信等级。IQR 是群体分散程度，不是中位数置信区间。`confidenceInterval`、`ratingCoverage` 和缺少的 FC/DF/Clear 保持 null；样本数不能补出这些统计。

如 Rating 模块显式批准 nearby source reference，Q25/Q50/Q75 仍标为在原始中心实际观察到的分布，不称为新查询中心的重加权结果或插值。个人 PB 和目标仅标记相对四分位区间，不给精确百分位、成功率或下一次演奏预测。目标校准使用仍须具有独立个人证据，并继续通过既有 B4 类型专用门槛。

另有显式 `estimated_coordinate` 敏感性实验：使用本地 manifest 已验证的旧 Bot 配置对同一份已授权个人快照重算，只有精确复现导出中心时才可进入实验。契约绑定当前配置、旧配置及输入记录的内容摘要。个人中心复现不能证明 Agent 所有群体成员使用了该配置，因此 `producerConstantsBindingVerified=false`、`constantsEquivalent=false`、`queryMatched=false`，配置归属始终标记 estimated。可观察的分位数仍是原始真实聚合数据，`ratingMappingEstimated=true` 单独描述坐标转换的归属假设；两者不会混成“精确匹配的真实分布”。这种 Limited 证据仅允许独立实验排序与目标上下文，不能独立产生目标、证明可达性或进入 Ready-Now。

真实原生制品未含多个 Rating 中心或达标者联合统计，因此本模块不输出达标玩家 Rating 分布，也不通过反转单中心四分位数编造它。
