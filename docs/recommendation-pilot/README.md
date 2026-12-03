# BOT-R0 / BOT-R1 候选验收

本轮交付是默认关闭的 Bot 试点实现及合成对照证据；尚不能证明真实推荐效果提升。

后续更新：Owner已提供R5.1.3聚合包和191条历史反馈，详见 [真实材料交接与复用报告](agent-handoff.md)。原生解析和185条已评/6条待评分类已完成；缺少身份、统计与匹配语义的补充契约，仍不启用校准。以下“尚未收到材料”的描述仅记录首次候选交付阶段。

基线为执行时 fetch 确认的 main `ed03eb65f177e93abcf964d1fe76f8f50b14b4d2`（0.26.5）。独立工作树 `/var/tmp/taiko-bot-r0-r1`，分支 `candidate/bot-r0-r1-cohort`。原工作区 `web.conf`、`v1_test_report.md` 未改。无 Viewer 修改、Rating 公式修改、生产配置修改、真实成绩读写、Agent 远端连接、部署、版本提升或正式 Release。源码属于独立 taiko-bot 仓库，不同步回 Sakura_bot 的旧 taiko 树。

## 交付边界

- 根 AGENTS.md 引入 [开发原则](../bot-development-principles.md)。三个子代理均被创建，但平台未给它们工具权限；实际实现和验证由 Lead 完成，未把建议冒充并行实现。
- `taiko_bot/recommendation_pilot/` 分离聚合适配、模型、评估、Bot 文本、运行时接入和反馈；现有推荐入口只增加显式 `试点` / `反馈` 分支。普通推荐、六维、目标、FC/DF 的既有解析、过滤、排序、图片路径保留。
- 定向查找本地 Bot 文档、相邻仓库中 cohort/recommendation 文件及已有交接记录，未找到本次可用的 Taiko Agent 匿名制品或既有 Owner Review 数据。已向 Owner 请求路径；没有访问另一台设备，也没有从逐用户 Agent 记录重新聚合。
- 此处区间协议为 Bot 候选输入契约；现已增加R5.1.3原生JSON/ZIP解析，保留其单中心核匹配语义。必须同时满足身份、Rating、得分和曲库版本定义才可用于校准，不能猜字段含义。

## M0 定向核查

调用链：`runtime/player/recommendation.py` → center/client `recommendation_support` → 既有 `sakura_taiko_core.recommendation.candidates` / target selection；本轮只读这些直接相关模块。

| 检查项 | 现有行为及结论 |
|---|---|
| 指标尺度 | 谱面 stamina/speed/rhythm/complex 参考为原始 0–100 AD/AE/AF/AG；玩家维度为 `sqrt(AI * raw * 15.5/100)`。二者并非同一尺度，当前 `score_dev` 直接比较它们。作为基线限制记录，未修正或复制算法。 |
| 指标方向 | 玩家六维按较大值选 best20；谱面指标越大表示维度负荷越高。`balance_score = abs(indicator deviation) - 2*score deviation - 1.5*accuracy factor`，严格组按该值升序；不能把该字段直接当成功概率。 |
| 中位数 | 参考为按个人维度选出的 best20 对应**谱面指标**中位数，仅正值进入维度中位数；不是玩家六维数值中位数。rating/大歌力/精度力的谱面指标来自 const_to_score。 |
| 严格区间 | 闭区间 `[0.9*median, 1.05*median]`；未玩另需绝对偏差≤0.10；谱面 Rating 指标≤best20谱面Rating中位数+0.2。 |
| 候选过滤与排序 | 原可用谱面过滤、best20 排除、strict/loose 分组、未玩/已玩配额和补足顺序全部保留。 |
| 身份去重 | `(default song id, level)`，默认版本映射必须包含组内默认ID本身；host 的 identity_inputs 提供完整组映射。仅映射别名会形成不同 namespace，测试不得伪造不完整映射后指责基线失效。 |
| 已完成目标 | score 达到正式目标过滤；FC 或 DF 记录完成 FC 后过滤；DF 记录完成 DF 后过滤。试点从既有候选接入，不恢复这些已过滤歌曲。 |

`m0-golden.json` 保存从独立导出的上述 main Core 生成的 42 个合成案例输出 SHA256 和 7 个相关源文件 SHA256。每次测试精确比较字段及顺序形成的摘要，不用近似排序消差。输入是固定 48 谱面、25 成绩、6 个合成画像变体×7 个维度；不含真实玩家。Core/Application 源码 diff 为空。

## 匿名 Cohort 契约

`cohort.parse_artifact` / `load_artifact` 使用 `bot-cohort-v1`，逐层白名单并拒绝重复 JSON key；16 MiB、100000 行、50000 身份上限。未知字段（包括 player ID、昵称、HMAC、原始成绩列表）拒绝。`identities` 是公共曲库身份映射，不是玩家映射。

顶层精确字段：`schemaVersion, catalogRevision, scoreDefinition, identities, rows`。

- `identities[]`: `songId, level, canonicalChartId`。必须由受信任制品生产者给出已核验的公开谱面身份；重复 source pair 或同 canonical 多映射拒绝使用，不以曲名/相近 ID 补全。候选列表出现重复 canonical 时，两行都不使用 Cohort。
- `rows[]`: `canonicalChartId, ratingDefinition, ratingPosition:{low,high}, distinctPlayerCount, effectiveSampleSize, scoreQ25, scoreQ50, scoreQ75, medianCI:[low,high], observed:{denominator,clear,fc,df}, coverage, modelVersion, snapshotRevision`。
- `ratingPosition` 为 Rating **数值**的左闭右开区间，不是排行榜名次或百分位。中心定义 `bot-center-core-0.1.1:AI_rating:top20:preserve:v1`：直接调用既有 `aggregate_topN_value(...,'AI_rating',20)`（包含原加权和补偿），不折叠重复版本；不是重新计算或更换 Rating。
- `scoreDefinition = hiroba:chart-personal-best:points:v1`：同谱面玩家 PB 点数的横截面分布；不能混入单次尝试分数、良率、不同难度或不同版本计分。量纲不能由分位数大小猜测。
- `observed` 必须是具有明确观察窗口的独立玩家数，不是尝试次数；DF包含于FC、FC包含于Clear。分母≤distinctPlayerCount。`coverage` 为该区间具有此谱面可用观察的玩家占生产者匹配池的比例；生产者需要在 snapshotRevision 对应清单说明窗口、选择偏差与覆盖分母。
- `medianCI` 契约为生产者计算的中位数95%置信区间。区间宽度与 IQR 是不同概念，不用 IQR 伪装置信区间。生产者不能提供时拒绝整份制品；不在 Bot 用逐玩家记录重算。
- 同一匹配落入两个区间时拒绝。版本/量纲不符、样本不足、宽区间或低覆盖均回退。暂定 gates：独立玩家≥30、ESS≥20、coverage≥0.5、中位数CI宽≤100000点、IQR≤200000点。这些是保守试点门槛，**未经真实数据调参验证**。
- `catalogRevision` 为 `cohort.catalog_revision` 对 `rating_structured_with_ids.json`、`song_data.json`、`taiko_goku_onis.json` 及存在时 `song_data_raw.json` 的名称和文件SHA256组合摘要。生成候选前后重验，曲库发生变化则丢弃本次结果。

可参考 `tests/recommendation_pilot/fixtures.py:aggregate` 的完整合成结构，不将它配置为生产数据。

## M0–M3 行为

所有模型接收一次既有算法返回的相同有序候选，使用相同个人快照、曲库、Rating位置和正式目标。

| 模型 | 候选行为 |
|---|---|
| M0 | 原有序候选深拷贝；试点展示层添加 PB/正式目标上下文不回写原候选。原命令依旧返回原图片。 |
| M1 | 可靠证据只附加群体 Q25/Q50/Q75、CI、样本和观察数；正式目标及顺序不变。 |
| M2 | 在同 strict/unplayed/target 分组内，有可靠证据的位置优先展示正式分数目标位于群体 IQR 的候选，组内保留 M0 顺序。不加权混合不同尺度。没有分数目标的普通/专项/皇冠模式暂只展示参考，排序不变。 |
| M3 | 若正式分数目标>Q75且 PB<Q75<正式目标，增加 Q75 作为可选阶段目标；正式目标不变。PB 已高于 Q75、不明PB、已完成目标、FC/DF 均不生成分数阶段目标。 |

无证据行原位、原字段不变；所有证据缺失时四组输出与M0完全相等。群体较低不能推出个人能力不足；分位数、FC/DF观察比例均不作为个人成功概率。未实现 TCIM 或固定50/50融合。

## Bot 体验与反馈

验收用隔离 Bot 环境显式配置 `TAIKO_RECOMMENDATION_PILOT=1`；可选 `TAIKO_COHORT_ARTIFACT=/绝对路径/匿名制品.json`。本轮未写入这些配置，生产仍默认关闭。中心 profile 支持试点；client Core/Rating 定义不同，暂保留其旧推荐并提示中心限制。

命令示例：

- `推荐歌曲 试点 M0 综合`
- `推荐歌曲 试点 M2 冲分 紫雅`（极/紫雅/粉雅/金雅）
- `推荐歌曲 试点 M1 皇冠 FC`（或 DF）
- `推荐歌曲 试点 M3 专项 体力`（六维中文全名）
- `推荐歌曲 试点 M0 自由探索`（本轮是既有综合候选的探索展示，不新增随机选曲策略）
- `推荐歌曲 反馈 <会话> <序号> 想试试`

最多20首，以原消息机制返回歌曲/难度、类型、PB、正式目标和分差、理由及可靠 Cohort。普通推荐缺少正式分数目标时不凭空预测目标。目标推荐少于原图片最小行数时，试点可以文字展示既有候选；默认图片行为不变。尚未做真实平台长消息送达验收，需在 Owner 的隔离 Bot 验收中确认。

反馈支持想试试/目标太高/目标太低/不喜欢歌曲/暂时不想练，分类为兴趣/目标/歌曲偏好/练习意愿。私有 `${storage_dir}/recommendation-pilot/feedback.sqlite3` 存储，0600文件、0700新目录；会话绑定 actor+授权目标、30分钟过期、最多1000会话。同项同类别反馈幂等更新，事件最多10000条/90天（新会话时清理过期事件）。事件记录候选上下文和制品版本，不保存 PB 或玩家原始成绩。身份只在短期私有会话内用于授权，不进入匿名 artifact。每次反馈复用现有 provider 授权并重验，没有画像更新、SQL成绩写入或反馈后自动降级能力逻辑。临时兴趣不能等同实测接受率。

## 对照证据与待验收项

[合成对照摘要](comparison-summary.json) 为42例、四臂、同输入结果；完整可重建案例保存在 memory QA evidence，包含Owner Review键及四组输出。案例键包含输入摘要、曲库、目标、模型版本和输出内容；`review_queue` 复用精确匹配的既有审阅，输入/输出变化才重新入队。本轮找到的既有审阅数为0，**已完成真实Owner Review数为0**。这42例用于协议与行为检查，不冒称30–50个真实代表性玩家案例的Owner验收已经完成。

评估 `evaluation.metrics` 提供 MAE、MedianAE、Precision@K、NDCG@K、CandidateCoverage、TypeCoverage及有效标签数量。分数预测必须显式传入，不能把推荐目标或Q75阶段目标当作个人分数预测；M1 Q50 如作为研究预测量，仍需独立时间窗的持出标签。缺失真实分数/独立相关性标签时相关指标为null；排名标签缺失不按不相关处理。兴趣率、实际接受率分别统计，后者无实测行为时为null。

本轮 Coverage 分母是各案例固定M0候选池/类型，并非全曲库覆盖率。合成候选四臂覆盖一致只能证明未丢候选，不能证明召回提高；正式评估需另报全资格曲库覆盖及综合/冲分/皇冠/专项/探索类型覆盖。没有真实聚合与持出标签，不报告MAE或NDCG提升。

验收下一步：材料已收到；按 [交接报告](agent-handoff.md) 补齐实际 producer 的核匹配、观察定义、身份/计分版本及缺失统计语义。历史185条评价保留复用，不重复要求审阅；新的30–50例模型对照需明确与旧案例是否同一输入/目标/输出。接受候选后另行决定启用范围。此候选不申请部署或正式Release。

## 定向验证

通过既有 `scripts/memory/run_qa.sh`（2/3 GiB、串行隔离），使用合成输入、文件/网络/子进程访问保护。未执行全曲库扫描、图片历史生成、Core全量回归或部署验收。

```sh
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 /opt/taiko-bot/current/bin/python -I \
  /var/tmp/taiko-bot-r0-r1/scripts/recommendation_pilot/run_qa.py
```

运行器使用候选工作树的冻结Core源码及现有已安装的Application/依赖；不向生产环境安装包。其他机器应使用含当前Bot依赖的隔离解释器替换上面路径。`--report-only` 仅生成对照报告；不冒称重跑测试。

- `qa-20f85d58018a`：从独立main源码导出冻结42例M0。
- `qa-ab535ee46a14`：初轮23测试发现两处问题：合成默认版本映射不全、M3在PB高于Q75仍生成PB+1。均修正，未改M0。
- `qa-d87c63399e6e`：29/29测试通过，包含实际handler授权路由→host→adapter→模型→文本→反馈的合成边界验证。报告导入随后因`-I`不包含脚本目录失败，测试成功与runner失败分别记录。
- `qa-63e2d7e3a188`：修正报告脚本路径后仅生成报告成功，0 guard violation。未重复已通过的29项测试。
- `qa-bf972d2082ec`：新增每页5首的文本分页后，8项相关测试通过；全局序号与反馈序号一致。
- `qa-e11bcb3d43f7`：最终14项Bot/反馈/授权相关测试通过；新增记录请求模型与实际回退模型，并验证反馈存储失败时返回原命令提示。与前一轮未修改的16项基线/契约/模型测试合计30项有效验证，guard violation均为0。
- `qa-6413285c6f52`：将纯合成报告导出为仓库摘要和 [42例待审阅预览](owner-review-preview.json)，完整报告SHA256写入摘要。42/42 M0不变，18例M2顺序变化，49项可选阶段目标；这些都是行为差异计数，不是推荐质量提升。

文本分页：追加 `第1页` 至 `第4页`，每次重新查询当前快照，默认第一页5首；原20候选的排序不截断。推荐反馈使用当前消息的会话和全局序号。完整制品版本保存在私有反馈上下文，展示仅截取前24字符以控制消息长度。

最终文本细化后，`qa-b4f4514b06bc` 的14项相关测试通过：皇冠目标显示“全连/全良”，六维候选理由展示相对best20谱面参考的偏差，默认命令、授权和反馈链路均保持通过。此后只有报告文字与Git收尾操作。
