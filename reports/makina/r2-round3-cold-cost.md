# MY MAKINA R2 第三轮 · 超长历史首次补算

**验证范围**　单机 PostgreSQL 16，5 年集中练一首的合成账号。复用[单谱探针](../../tests/da2/makina_r2c_single.py)和[既有核对方法](r2-round3-single.md)。一次性实验库，查询走应用角色和 RLS。没有访问真实成绩、玩家身份或消息平台。

## 首次访问和后续访问

首次访问包括建立尚未补齐的累计进度、查找固定回忆、补写 21 期季度和 4 期周年、生成个人回忆、构造文字主页和写入模拟送达回执。后两次访问分别对应只变化一张谱面和成绩不变。单位均为毫秒，追加与预热各取 5 次中位数。模拟 OneBot 本地接收，不含客户端或网络。

| 练习事实 | 早期首次主页 [48e1116](r2-round3-single.md) | 本轮集成首次主页 | 单谱新 PB 后主页 | 预热文字主页 | 原生全发布夹具 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 30,000 | 6,715.4 | 3,176.6 | 197.85 | 50.31 | 242.06 |
| 100,000 | 22,717.4 | 10,907.9 | 238.26 | 64.45 | 1,352.20 |

集成基线为 `c1552e1` 加本次改动（`dd29072`），包括同批完成多个纪念日的合并读取。3 万、10 万实验各通过 1 项，耗时 39.52 秒与 146.95 秒。最初建库和全发布时间另计，成绩发布夹具负责准备输入。每次访问复查授权，读主页不重放发布清单。最后两次完整对账、三段抽样及原生端点核验均通过。10 万组中，签发新目标前已累积 95,008 个游玩事实和 5,007 个 PB，本周仍只有一个基础名额。新目标刚签发、练另一首、原谱停滞、原谱进步四次查看任务的最大执行节点依次为 1、3、5、7 行。跨周清单核实首个完成日最大节点为 1 行。

上述两次测量后，把同日与跨日清单两处读取证据的 SQL 提取为一次共用读取。最终代码另跑 3 万组，49.71 秒通过，跨周清单最大节点仍为 1 行。该次共享机器上首访 3,698.1 毫秒，追加中位 268.70 毫秒，预热中位 61.40 毫秒。10 万组的首访、追加与预热计时均在测试加清单之前。

预热超过 50 毫秒参考值，首次补算依旧有明显等待。10 万组带查询计划采集的原谱停滞与同批新增九首探索两次请求各约 507、508 毫秒，插桩会额外执行只读查询。单谱日常追加已低于 500 毫秒参考值。上线审核时应分别观察历史首次补算、受反证触发的修复、正常新成绩和无变化访问。不能从这组偏斜输入外推所有玩家的请求时间。

## 耗时分解和等价性

最初对 3 万组的第一次 `service._prepare` 做函数剖析，插桩下约 10.0 秒。发现季度和周年重算约 4.1 秒，两次练习历史读取合计约 3.2 秒，重复解析同一目标、计算未使用的分组标识和按列名访问 PG 行占用明显时间。随后去掉函数剖析，针对同一合成起点，依序执行原逻辑、候选、候选、原逻辑，10 万组再执行一次候选。每轮记录相同授权下写事务内的耗时，提交前比较 11 张表并撤销事务。最后回到正常结算，完成全量进度和证据核对。

两组配对实验只替换 `b874cfe` 的 `continuous_history`、`progress_index`、`memory_window`、`memories`、`chapter_evidence`。保留原逐纪念日算法，避免混入后续合并读取的收益。表内为每组中位数。分段分别取中位数，不相加估算总耗时。

| 事务内操作 | 3 万原始 | 3 万候选 | 10 万原始 | 10 万候选 |
| --- | ---: | ---: | ---: | ---: |
| 进度与成就 | 1509.0 | 1122.0 | 5504.0 | 4082.0 |
| 固定回忆候选时间范围 | 328.5 | 71.5 | 494.5 | 139.0 |
| 固定回忆核对 | 1269.0 | 64.5 | 4607.5 | 270.0 |
| 季度和周年 | 2506.0 | 1652.5 | 7938.5 | 5272.0 |
| 个人回忆及节点 | 739.5 | 720.5 | 2313.0 | 2317.0 |
| 写事务合计 | 6400.2 | 3661.2 | 20893.6 | 12036.5 |

每轮按本账号读取 `practice_sync_cursor`、`makina_progress`、`growth_memory`、`personal_memory`、`achievement_unlock`、`inventory_entitlement`、`makina_review`、`reward`、`profile`、`weekly_reward_budget`、`weekly_reward_opportunity`。对每张表按完整行排序后比较行数和内容摘要，两组各轮全部一致。首次补算提交前每组各有 262 行派生进度、18 个固定回忆、7 张个人卡和 25 份周期回顾。原有历史前缀没有逐条模拟发奖，账本只有期初一笔，不能用此测试代替[长期经济核查](r2-round3-economy.md)。

## 为什么可以缩小读取范围

- 原始全量成就核算仍使用原分组标识。增量计数和固定回忆已有谱面、发布和事实 ID，可以直接用它们分组。读取行时复用已解析的目标。同一份章节里的重复专项动作只解析一次，周期、谱面、得分、目标和每个候选证据仍分别校验。
- `practice_revision.key` 给每次修订添加 `revision/` 前缀。扫描修订时先用这个键筛选，再读取真实证据。独立金合格时间继续从原目标读取。主线 `7aa8c76`、一轮 `a45b74c`、二轮 `75a11b2` 均没有另一种带 `refines` 的历史修订格式。
- 首次练习、首次进步和首次专项三类固定回忆，可以利用进度中最早 100 个已知练习日。至少 2,048 条练习且这些日期都已具备时，以第 100 日次日上海零点为查询上界。保留全部起点未知、较早或与上界重叠的事实，保留旧版证据和对所有后续撤回的检查。只有每个所需的首次事件都已找到、其最晚可能时刻都严格早于该上界，才可使用这组结果。排除的记录最早也只能从上界开始，不会改变首次时间、并列或不确定范围。若以上条件缺一个，就恢复完整判定。该上界不写入游玩日期。
- 联合回归发现 [旧清单用例](../../tests/makina/test_r2b_memories.py)曾被 `48e1116` 破坏。验证该提交前一个版本用两首都有独立时间的记录写入 `day/1796090620`，该提交和 `b874cfe` 都改成了 `day/1796054400`。同日加入并完成清单时，只有独立一局且未发现更早的可能区间，才保留最初的来源时钟日键。证据仅能确认同一天时按日保存，跨日仍不填日期。两种日键均保持 `occurred_at` 为空，界面只展示日期。保留全部旧断言。

## 定向复跑

按[隔离环境说明](r2-round3-shared-tests.md)为每场 PG 实验新建独立数据库，结束后清理。下列命令在仓库根目录执行。[6 个新增反例](../../tests/makina/test_r2c_cold_cost.py)单独通过，覆盖上海午夜恰好命中上界、跨周重叠、Hiroba 区间、分批首访、重复动作跨月和同日清单。SQLite 联合 **202 项通过，用时 269.129 秒**，外部访问违规为零。PG 补证、信件、权益、旧版兼容 18 项通过，用时 97.50 秒。

```bash
# 每个规模单独运行
R2C_SINGLE=30000 R2C_TRACE_COST=1 unshare -n python -m pytest -p no:cacheprovider -q -s tests/da2/makina_r2c_single.py
R2C_SINGLE=100000 R2C_TRACE_COST=1 unshare -n python -m pytest -p no:cacheprovider -q -s tests/da2/makina_r2c_single.py
unshare -n python -IB tests/makina/run_qa.py --patterns=test_r2c_cold_cost.py,test_r2c_single.py,test_r2c_progress_audit.py,test_r2c_projection.py,test_r2c_evidence_audit.py,test_r2b_chapters.py,test_r2b_letters.py,test_r2b_memories.py,test_r2c_read_bounds.py,test_r2c_retraction.py,test_r2c_reset_album.py,test_r2c_practice.py
unshare -n python -m pytest -p no:cacheprovider -q -s \
    tests/da2/test_growth_postgres.py::test_earlier_practice_reconciles_the_same_memory_without_new_rewards \
    tests/da2/test_growth_postgres.py::test_frozen_delivery_progress_and_cross_week_recovery \
    tests/da2/test_makina_r2c_chapter_review.py \
    tests/da2/test_makina_r2c_equivalence.py::test_crown_edges_after_an_unchanged_publication \
    tests/da2/test_makina_r2c_equivalence.py::test_repaired_weekly_album
```
