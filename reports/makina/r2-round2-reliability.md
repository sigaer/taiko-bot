# MY MAKINA 第二轮 · 可靠性

2026-12-25　候选验证。全部为合成账号和隔离数据库，未发送真实消息。

## 送达与庆祝

带庆祝内容的回复在发送前先写一条短事务的发送意图 `makina_send_intent`，每个庆祝事件一行，主键保证同一事件只有一个进程持有。发送期间没有写事务和数据库锁。平台确认后，访问回执、已庆祝事件和意图清除在同一事务内完成。没有庆祝内容的回复不写意图，数据库成本不变。

| 情形 | 行为 | 验证 |
|---|---|---|
| 同一请求重复到达 | 已有回执则不再回复 | `test_same_request_in_two_processes_is_answered_once` |
| 两个进程同时庆祝同一成绩 | 后到者等待，对方确认后重新选取内容 | `test_another_process_waits_and_then_tells_something_else`，PostgreSQL `test_two_processes_on_postgres_celebrate_once_without_an_open_transaction` |
| 对方发送失败 | 等待者接手庆祝 | `test_failure_elsewhere_hands_the_celebration_to_the_waiting_process` |
| 对方长时间无结果 | 最多等 20 秒后接手，可能重复 | `test_a_hung_send_delays_another_process_for_one_lease_only` |
| 发送超时或取消 | 意图标为 `unknown`，下次可再次庆祝 | `test_unknown_outcome_is_kept_as_unknown_and_a_refused_send_leaves_nothing` |
| 平台明确未送达 | 删除意图，下次照常庆祝 | 同上 |
| 平台确认后、写入前进程退出 | 意图过期后再庆祝一次，奖励不重复 | `test_killed_between_platform_confirmation_and_commit`（真实子进程退出） |
| 确认后数据库繁忙 | 立即重试一次。仍失败则留在进程内，该账号下次回复前按原时间补写 | `test_a_busy_ledger_gets_the_confirmed_receipt_on_the_second_write`、`test_a_receipt_that_could_not_be_saved_is_written_before_the_next_reply` |
| 期间改绑或切换账号 | 待补回执只在原绑定下写入，不带到其他账号 | `test_a_saved_receipt_never_crosses_a_rebinding` |
| 发送后撤权 | 不写回执，也不留待补 | `test_revoked_after_sending_is_not_remembered` |
| 延迟同步 | 事件键与到达时间无关，已庆祝的同一事实不再庆祝 | 第一轮 `test_r2_delivery.py` |

**结果未知时宁可重复。** 奖励本身幂等，重复庆祝只是多说一次，漏掉则可能让玩家看不到重要突破，因此未知结果不算已庆祝。

**平台无法保证的边界。** QQ 不提供按请求查询送达结果的接口。以下情况仍可能重复庆祝一次：平台已收到但确认超时；确认后进程立即退出；确认后数据库持续不可用且进程随后重启；一次发送超过 20 秒且另一进程同时处理该账号。确认后若连授权复核所需的数据库也不可用，无法区分断线与撤权，按撤权处理，不留待补回执，也可能重复一次。平台确认也不代表玩家已看到。

待补回执每账号至多 8 条、共 256 个账号，超出丢弃最旧的。意图行在同一玩家下次庆祝时清理 30 天前的记录。

## 数据库

新增 [`growth_008.sql`](../../da2/sql/growth_008.sql)，只有一张表，不含奖励或成绩。SQLite 由 `r2_schema.migrate_delivery` 建立。代码上线前须先完成此迁移。回滚删除该表及第 8 版记录即可，只丢失未完成的意图。升级、中途失败、回滚和再次升级由 `test_upgrade_failure_and_rollback_keep_earlier_receipts` 覆盖。

## 统计缺陷

| 缺陷 | 影响 | 处理 |
|---|---|---|
| 建档不满四周的账号也进入 1 周或 2～3 周分层，且没有提示 | 新近建档者被误读为低频玩家 | 分层仍表示已核实周数，另报观察期不足的账号数 |
| 忽略较早的无法识别请求 | 老访客进入首访队列，W4、W12 分母偏大 | 不作为首访 |
| 同上，发生在回忆页 | 复看被当成首次查看，复看率分母有误 | 不作为首次查看 |

新增个人回忆、清单编辑、套装使用及周信转化口径，见[统计说明](r2-visits.md)。周信的 7 天和 14 天窗口是本轮暂定值，长期策划没有规定，需 Owner 确认。

**已知低估。** 已单独买齐部件的玩家通过套装一次穿上时，回执只有套装标识，不计入使用。套装内称号不会随套装装备，仅补购称号后装备套装会被误计。加入清单的回复未确认时不计转化。

## 三项 PostgreSQL 历史测试

| 测试 | 判断 | 证据与修复 |
|---|---|---|
| `test_historical_sidecars_replay_exact_owner_and_reject_conflicts` | **真实缺陷**，另有夹具隔离问题 | 成绩库改为六表存储后，同一次提交在被新成绩取代前后有不同摘要，旧 Hiroba 证据因此无法核对。现记录并核对该提交的全部已验证名称，未知摘要仍拒绝。夹具另需逐例重置账号级成绩来源。用旧读取代码运行新增回归测试会失败 |
| `test_promoted_run_aggregate_checks_and_disposable_replays[True]` | **兼容性问题** | 成绩来源已改为账号级共享，新运行编号不再代表空来源。验收探针原本会尝试写入一条空成绩，被自身检查拦下。现探针不写成绩，只核对来源前后未变 |
| 同上 `[False]` | 兼容性问题，另有**夹具过期** | 探针修复后才露出：新增的 30 星砂称号让夹具中的玩家买得起商品，与「无人可购买」的前提矛盾。夹具改为先真实购买，断言未改 |

没有删除、跳过或放宽断言。**限制：** 本修复之前已被取代的旧提交没有保存当时的摘要，其 Hiroba 证据仍按无法核实处理。
