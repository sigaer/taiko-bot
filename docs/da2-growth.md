# DA2 推荐、练习证据和 Makina

2026-12-14，Bot #33。本文覆盖隔离 PostgreSQL 业务入口与离线导入。本文所列测试使用合成玩家和快照，未操作生产库、生产凭据或历史文件。

## 运行边界

在专用测试集群安装 `score`、`portfolio`、`principal`、`growth` 和 `catalog` 全部迁移。用同一个新 UUID 调用 `da2.runtime.activate`，其中 `growth` 通过 `rules=` 显式传入 `da2.growth_rules.FILES` 对应的五份规则原始字节，曲库由 `da2.catalog.seed` 初始化。以该 UUID 设置 `TAIKO_DA2_RUN_ID` 后再启动业务解释器。每个解释器使用一个运行编号，规则与目录版本在该运行内冻结。缺失授权、运行编号无效、连接或校验失败均不会切回 SQLite。未设置该变量时，原部署入口保持不变。

* `BatchStore` 的查询、重用、轮换、投递、持有清单、事件和 Publication 追赶使用玩家级事务锁。前台和预计算保留原有优先次序。PG 按运行编号和玩家隔离，事件按插入顺序返回，投递 ID 延续该玩家原有序号。
* `Ledger` 在同一事务中记录目标、奖励、资产、成就和同步水位。各运行内的账本写入串行化，目标和账本自增键从已导入的高水位续写。只读状态使用可重复读。配置、展示副本和 Hiroba 采集凭证分别由各自域管理。
* `practice_evidence` 在 Source 的共享租约下允许独立登记关注谱面，检查点使用独占租约的写事务。已保存凭据保留原始 JSON 文本以便复算哈希。缺少父链、谱面覆盖或摘要异常会阻止证据消费。

## 导入与晋升

源迁移运行和业务运行必须不同。迁移框架负责 COPY、分区状态和读回校验。以下接口均只接收显式指定的独立离线快照，业务进程仅使用晋升后的记录。

| 离线数据 | 导入 | 晋升至当前隔离运行 |
| --- | --- | --- |
| 推荐分库 | `import_shard(engine, export_shard(path, 'portfolio', scope_key))` | `da2.growth_promote.promote(conn, 'portfolio', engine.run, scope_key)` |
| 练习证据分库 | `import_shard(engine, export_shard(path, 'practice', scope_key))` | `da2.growth_promote.promote(conn, 'practice', engine.run, scope_key)` |
| Makina 32 表账本 | `da2.growth_ledger.import_ledger(engine, path)` | `da2.growth_ledger.promote_ledger(conn, engine.run)` |

分库入口分别位于 `da2.relations` 和 `da2.shards`。分区键沿用已核准的来源或玩家标识，不推断跨系统账号关系。晋升前重新核对迁移分区摘要、原文行摘要和来源表清单。推荐 JSONB 会规范对象键顺序，来源的完整文本独立保存在 `export_line`。批次与事件保留原始相对顺序，业务校验覆盖主键、空值、载荷和顺序。旧版不含原文行的迁移运行需要用新映射版本重新导入。

每次只晋升至尚无业务行的对应范围。在事务内读回全部投影并写入同一笔晋升回执。重试时校验来源与首次回执，保留随后发生的业务更新。运行内只接纳一份 Makina 账本。若档案余额与奖励总和不一致，迁移运行隔离该分区，不改写原始余额。

## 历史展示与 Hiroba 采集回执

`da2.growth_receipts` 只读取调用方逐项指定的独立离线文件。输入路径需要保留原有的哈希目录和文件名。每个文件单独形成迁移分区。可通过 `expected_sha256` 传入已核准清单中的原文字节摘要。未传入时，导入时计算的摘要可检验后续复制和读回过程，不能独立证明快照生成之前的文件来源。Hiroba 采集时间等不在成绩行哈希内的字段，须由快照来源保障。

| 回执 | 离线导入 | 晋升 |
| --- | --- | --- |
| 已展示卡片 | `import_display(engine, path, player, batch, action, expected_sha256=...)` | `promote_display(conn, engine.run, player, batch, action)` |
| Hiroba 采集 | `import_hiroba(engine, path, player, commit, expected_sha256=...)` | `promote_hiroba(conn, engine.run, store, commit)` |

展示文件走 growth 域，原文保存于 `growth.ledger_row`。晋升需要对应玩家的已晋升推荐批次、原始分配记录，并复算冻结卡片的完整可见内容。Hiroba 文件走 score 域，原文保存于 `score.export_line`。晋升时传入当前运行的 `PublicationStore`，在共享租约下读取精确历史提交的原始成绩，逐项核对来源、账号、序号、对象哈希、谱面唯一性以及行摘要。两种写入都在业务域事务内读回 JSONB 并比对规范化摘要。

文件格式或来源摘要不符会隔离原文。缺失业务归属或与已存凭证冲突会阻止晋升，既有记录保持不变。同内容重试可返回原回执。导入和晋升不会触发结算、补发奖励或修改历史成绩。

## 验证范围

`tests/da2/test_growth_postgres.py` 在上述专用集群运行，覆盖推荐冻结、投递与事件重放、跨周奖励归属、两个并发结算、提交前中断、Hiroba 证据、绑定撤销、规则冷启动、练习证据校验、晋升恢复、账本余额和不可变历史权限。前台用例通过实际绑定、Publication、BatchStore、NativeReader 和 GrowthEngine 入口调用。候选集合由测试提供，历史展示副本和 Hiroba 采集回执通过合成文件导入、原目录隐藏和业务回读。未验收完整模型计算或真实分库切换。

隔离运行 `34889b56-5a3b-49a5-b9f6-e1913d35df66` 使用合成数据实际导入并晋升 93 个推荐分库的 5,933 行和 88 个练习证据分库的 7,084 行。该数值仅用于检验分区覆盖和顺序，不计入真实迁移统计。
