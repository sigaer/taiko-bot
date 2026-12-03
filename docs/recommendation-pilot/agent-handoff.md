# R5.1.3 聚合与 iteration-03 反馈交接

Owner 在候选提交 `3c333b75f3e43b70ecf974e9dcd0ad5b86710519` 后提供两份文件。本次已读取、校验并接入原生聚合/历史反馈解析边界，更新“缺少交接材料”的旧结论。**真实聚合已收到，但仍不足以启用 Bot 校准；默认及缺失证据回退均为 M0。**

## 文件与完整性

| 文件 | 大小 | SHA256 |
|---|---:|---|
| `07_OWNER_FEEDBACK_TEMPLATE.csv` | 19082 bytes | `ec9c7e81b2cfc30c1006d2b9656b78f5a6fd1ae21fe7f13eb17c03dda0ba04f7` |
| `R5.1.3-Viewer群体证据-v1.zip` | 87935 bytes | `e925a1e3eccc9d571bfd111947a767ec37a15cef5e9645f672a280693e429006` |
| ZIP 内 `cohort-v1.json` | 275916 bytes | `b736cb99e05be452d1a637c0e2e588708a5d46f7c2ad9d93e633d90746ae9654` |

ZIP 只有聚合、Schema、读取说明、SHA256清单四项。已逐项校验聚合/Schema/说明的SHA256；这是传输完整性检查，不是生产者签名。程序不执行说明文件中的命令、不运行归档内代码、不连接 Agent 另一台设备。没有读取或导入逐玩家 Agent 原始记录。

原始CSV与ZIP仅保留在本机私有临时目录 `/var/tmp/taiko-cohort-share-inspect/`，未提交 Git、未放入生产 storage 或用户成绩目录。仓库仅增加纯合成测试、解析代码、匿名计数与待审键清单；不提交原始评语、个人目标、核中心Rating值或下载口令。

## 聚合边界

新增 `agent_cohort.py` 识别 `r5.1.3/cohort-v1`，`cohort.load_artifact` 统一接受原有 Bot 区间契约、原生 Agent JSON 或交接ZIP。不是新增运行配置或双数据源：仍由既有 `TAIKO_COHORT_ARTIFACT` 指向一个文件。此处是源格式适配，不是把未知语义强行转换成旧区间契约。

所有数据对象按白名单验证字段、有限数值、分位数单调性、独立人数/ESS、摘要、时间范围、唯一谱面身份。ZIP在内存中读取，限制成员与总大小，拒绝额外文件/路径/重复项/校验失败；不解压到运行目录。原生快照保留 chartIdentity、chartRevision、快照指纹、sourceManifest、Rating核中心、bandwidth、原始计量定义与观察时间。`canonical`/`lookup` 在现有证据不足时返回未知，原模型处理精确回退。

| 已确认 | 含义 |
|---|---|
| 743 张同谱记录 | key=`song ID:course`，course为1–5；不等于已验证Bot canonical身份。每行有独立人数、ESS、Q25/Q50/Q75、chartIdentity、chartRevision。 |
| 743/743 通过人数≥30、ESS≥20、IQR≤200000 | 数量门槛通过不代表身份、公式与不确定性契约已通过。 |
| 34 个宽组 | `course:stars`，64名玩家，每名玩家每组只抽一张谱；precision为扣滚奏击打率。 |
| 两种计量不能混用 | 同谱是加权国行总分分位数，宽组是非加权击打率分位数；宽组precision不能填入score、个人成功率或皇冠统计。 |
| 单个Rating中心、bandwidth=1.0 | 核匹配快照，不是遍历所有玩家Rating的分段表。未提供核函数或可外推支持域，不把bandwidth当成左右区间半径。 |
| asOf=`2026-11-22T19:42:28` | 无时区；保存原值，不替生产者补时区或作精确时效推断。观察范围与快照先后关系已验证。 |

仍缺少的可启用契约：

1. **谱面对应与计分版本**：chartIdentity/chartRevision 的生成规则或权威公开对照清单，CN-frozen-R3与当前Bot曲库/计分版本的对应关系。不能仅凭相同song ID、标题或course猜匹配。
2. **Rating与核匹配定义**：完整V1 Top20公式版本、加权/补偿、重复版本处理、核权重函数、支持域、单个中心能用于哪些查询。仅“V1 AI Top20”标签不能证明与Bot定义完全相同。
3. **得分观察定义**：需要明确同谱统计来自PB、单次成绩、时间窗内最佳还是其他采样；现说明只声明“加权国行总分”，不能替换成Bot的PB分布定义。
4. **覆盖分母和中位数不确定性**：matched-pool coverage及其分母、分位数置信区间/置信水平或可验证的不确定性摘要。不能将IQR当CI。713张谱的独立人数大于宽组64人，因此 `n / broad.nAccounts` 明显不是同谱覆盖率；不填固定1.0。
5. **Clear/FC/DF 观察统计与窗口**：当前包没有这些字段，不填0、未知玩家次数或由得分推测皇冠。皇冠试点不能从中取得有效观察证据。
6. **时间基准**：asOf与观察时间的时区及快照更新约定。

以上是缺失语义的明确入口，并非要求提供任何逐玩家数据。现在接受并保留聚合来源，不冒称已实现安全的可启用转换；未来收到补充契约后在同一适配器内收敛为已验证证据。

## 复用既有 Owner Review

CSV有 **191条**，键 `(iteration_id, case_id, output_type)` 无重复，均为 `iteration-03`。

| 类型 | 数量 |
|---|---:|
| practice | 8 |
| recommendation | 52 |
| score | 21 |
| reach | 86 |
| chart | 7 |
| fixed | 11 |
| random | 6 |

**185条已评价，6条Pending。** 177条judgment为“看后面几列”，后续列确有评价，不能误判成空反馈；6条Pending的notes为“留空”，不能误判成已完成。`owner_reviews.py` 保留原评价/修正/备注，使用稳定历史键与内容修订摘要；`pending_legacy_cases`只返回6条Pending，参见 [待审键清单](legacy-owner-review-todo.json)。不会要求Owner再审185个相同旧案例。

既有反馈可立即复用的产品结论：21条明确要求显示目标分数，20条要求推荐描述更清楚，4条要求考虑HS影响；还有7条专项练习修正，强调手序、完整上下文、复合长度、速度和体力负荷，而非只比较片段形状/BPM。

本候选已显示正式分数目标与分差、可选阶段目标、具体谱面指标偏差、同群体分布关系；没有正式目标或可靠校准证据时仍标为探索/专项练习，不为了满足“显示分数”伪造个人预测。HS/手序/长复合反馈作为后续专项选曲约束保留；本次不据此改写M0六维画像或另做复杂融合。

这些是历史定性评价，不是实际接受/游玩事件，也不是可直接计算MAE或NDCG的持出标签。CSV不包含原案例输入快照、目标定义与完整输出的绑定信息，因此不能只按“同一歌ID”把旧评价贴到本次M0–M3的新输出。`attach_prior_reviews`只接受调用方根据原冻结案例包核实的显式精确对应表；没有对应表时保留历史评价，新的模型案例维持待评，不假称旧评价已证明新模型效果。没有自动情绪分类、能力降级或拟造分数标签。

## 验证与结果

[导入诊断摘要](agent-handoff-summary.json)：真实743行均经解析；以同样743个公开键和**合成PB/目标**做拒绝边界探针，M0–M3各臂输出都与M0逐字段/逐顺序相等。该探针不读取真实Bot成绩，也不是743个真实玩家推荐结果。

- `qa-286e413347a2` / `qa-bd16cf5cd39d` / `qa-b1cbedd12145`：受限检查头部、schema、哈希、计数及反馈结构，未执行归档代码。
- `qa-92e9245c6779`：原生聚合与反馈导入；743行精确回退；185已评价与6待评正确分类。
- `qa-7ccc7695d763`：30项定向测试通过（13项新增交接测试 + 原契约/模型/host相关测试），guard violations=0。未重复曲库扫描、历史绘图、Core全量回归或部署验收。

复现导入（使用Owner下载到本机的两个原文件）：

```sh
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 /opt/taiko-bot/current/bin/python -I \
  /var/tmp/taiko-bot-r0-r1/scripts/recommendation_pilot/import_handoff.py \
  --cohort /var/tmp/taiko-cohort-share-inspect/download-92995 \
  --reviews /var/tmp/taiko-cohort-share-inspect/download-91630
```

只写当前私有QA evidence下的诊断计数与Pending键，不导出完整评语。测试复现沿用 `run_qa.py --handoff-only`。真实模型效果/实际接受率保持未测量；生产配置、默认推荐、Viewer、真实用户成绩、部署与Release均未改变。

初轮 `comparison-summary.json` 中的 `actualAgentArtifactAvailable=false` 是首次提交时的历史事实，现由本交接摘要更新。之后的合成报告将字段改为 `realAgentArtifactUsedInThisRun=false` 与 `realOwnerReviewsUsedInThisRun=0`，仅说明该次合成运行未使用真实材料，避免再次误报材料不存在；冻结M0证据未改。
