# BOT-R1.2 Cohort evidence status

R1.2 没有把现有 743 张谱面的 Agent 制品启用为真实推荐证据。匿名导出可以被现有 adapter 严格解析，但解析成功、ZIP 校验成功和样本数达标均不证明 Bot 身份、Rating、计分及观察语义等价。生产默认 M0 不变。

本轮只消费本地版本化导出，不连接另一设备、不读取 Agent 仓库或逐玩家原始数据。保留 `cohort.py` 和 `agent_cohort.py` 原实现；新增 `cohort_evidence_r12.py` 只负责独立证据呈现和更严格的语义门槛。

## 现有导出及缺口

本轮定向核对的 ZIP SHA256 为 `e925a1e3eccc9d571bfd111947a767ec37a15cef5e9645f672a280693e429006`，只有原四个成员，解压总长度 280,686 字节。既有 [匿名交接摘要](../recommendation-pilot/agent-handoff-summary.json) 记录内层聚合 SHA256 为 `b736cb99e05be452d1a637c0e2e588708a5d46f7c2ad9d93e633d90746ae9654`、743 张谱面及零可校准谱面；不复制私有制品进 Git。

已知语义仍沿用 [R1.1 契约记录](../recommendation-optimization/cohort-contract-todo.md)：冻结国行 R3，同谱 n 是独立玩家数，ESS 是权重有效样本量，同谱分位数是加权国行总分，宽组 precision 是扣滚奏击打率。两类统计不能混用。V1 AI Top20 核匹配 bandwidth=1.0 是单中心核快照，不是任意玩家可查询的硬区间。

尚未得到可验证补充：

- Agent chartIdentity/chartRevision 与 Bot canonicalChartId、Catalog Revision、谱面 sourceHash 的唯一对应及计分修订等价证据。
- Rating 完整公式、版本等价、重复记录/玩家处理和核权重支持范围。
- 每位玩家选取成绩的规则、PB 与逐次演奏的区别、窗口/来源语义，以及 asOf 时区。
- 匹配池覆盖分母、median CI 或经另行验收的不确定性策略。
- 如需皇冠群体参考，还缺独立 Clear/FC/DF 分子和分母。

缺行保持 unknown，不作零分/未玩推断。宽组人数不是同谱匹配池分母；历史摘要中有 713 张同谱人数超过宽组人数，恰好说明不得套用这个分母。743 张即使通过 n/ESS/IQR 原门槛，也仍全部 unavailable。用户要求复核的三张谱面同样不能展示“真实群体位置”，其目标与 PB 的具体对照只保存在本机私有报告。

## 两个问题分开

| 问题 | 输入与输出 | R1.2 行为 |
|---|---|---|
| A：相近 Rating 玩家的同谱 PB 分布 | Rating 条件下的 Q25/Q50/Q75、n、ESS、coverage、CI | 仅完整验证后展示当前 PB/目标所处四分位区间；不插值成精确百分位 |
| B：达到目标者的 Rating 分布 | 独立的目标达成条件下 Rating 统计，含去重、总体与选择规则 | 当前无联合/反向聚合，始终 unavailable；不对 A 求逆 |

PB 横截面不是下一次演奏成绩，分位数不是个人成功率。即使 A 可用，目标合理性也保持 `not_determined_by_cohort_alone`，不直接覆盖个人目标，不据低中位数否定个人能力。

## 已实现与验证边界

新增 evidence API 使用原 `Binding` 与原解析聚合，并要求内容指纹绑定的 `CohortContract`。它明确约束同一谱面/目录/快照/计分/Rating 版本、个人 PB 观察单位、每位玩家每谱唯一 PB、缺失处理、覆盖率分母、观察/发布日期/到期时间及时区和复核来源。该 sidecar 必须由受信的契约验证提供者产出；填写字符串不是完成外部证据验证。本轮没有注册真实 sidecar 提供者。

当前正向可用实现支持既有 `bot-cohort-v1` 的明确 Rating 区间格式。它不会把 R5.1.3 单中心核快照强制转换为该格式，也不会用新 sidecar 绕过原生 adapter 的阻断。真实接入的后续任务是提供完整版本化来源证据并验收适合核匹配的查询契约，而不是增加一个启用布尔开关。

合成定向测试覆盖可用正向路径、身份与所有 Revision、内容改动、低样本/低覆盖/宽不确定区间、缺失 PB、时区/时效、单中心核拒绝、Rating 区间边界和反向统计 abstention。测试证明边界行为，不证明推荐效果提升。真实总体分布和目标达成效果仍待证据与后续独立验证。
