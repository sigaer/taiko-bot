# R2 第三轮 · 共用成绩与推荐验收

## 结论

第二轮记录的 4 个失败、19 个 PostgreSQL 失败、9 个跳过及 Owner 展示导入失败均已复现并在隔离环境通过。基线为 `origin/main` 的 `7aa8c76a33b20995c3b304ce87889216bb20e83f` 与第二轮 `75a11b2e8a744ae8d4747c679b8f0b3a68f9d6e7`。同一 Python 环境、各自导出源码、独立 PG 16.16 临时集群，关闭 TCP，隔离网络与真实数据目录。仅使用合成数据和测试字体。

| 对照命令组 | main | 第二轮 | 定性 |
| --- | --- | --- | --- |
| `test_compute_pg`、`test_slim_backfill`、`test_specialist_direction`，缺 QA 目录和 SLIM 测试 DSN | 13 通过，4 失败，9 跳过 | 13 通过，4 失败，9 跳过 | 旧夹具和环境 |
| `test_runtime_score`、`test_score_state` | 6 通过，19 失败 | 6 通过，19 失败 | 主线问题，详见下表 |
| `test_compute_pg`、`test_postgres`、`test_score`、`test_specialist_direction`、`test_owner_display_boundary`，已提供 QA 目录 | 37 通过，3 失败 | 37 通过，3 失败 | 2 个目录存储夹具错误，1 个导入错误 |

这些执行组有交集，不能把数字相加。第二轮没有留下 119 个通过项的逐条清单。本轮保留确切复跑命令，未将其他未执行测试计入结果。未发现这批失败由前两轮或本轮引入的证据。

## 逐项复核

- `test_offline_worker_materials` 需要有效的谱面难度与 V2 常数 CSV，以及当前的 `da2_catalog.shared_dataset`。改为验证 12 个字段的回读、别名和冷启动。
- `test_running_bot_reloads_derived_lookups_after_catalog_publish` 缺少 SLIM 表和称号关联，且仍向已退役的歌曲目录写数据。改用当前目录发布接口，逐次核对等级、曲名和派生缓存。
- `test_specialist_direction` 两个环境变量缺失会报 KeyError。保留配置的 QA 证据路径，单独运行时使用自动清理的临时目录，写入 M0 对照后再读回确认。未改普通推荐打分、排序、冻结样例或材料摘要。
- `test_owner_display_boundary` 使用限定导入，独立测试目录挂载公开字体，实际调用图片渲染并检查绘制的字符串及泄漏边界。
- `test_slim_backfill` 9 项因未指定临时库 DSN 而跳过。使用与主库无关的独立 PG16 后全部运行，并同跑 `test_slim_dependency_hash`。

以下均为 `tests/da2/test_runtime_score.py` 的用例，省略 `test_` 前缀。SLIM 当前状态按来源持有，无法靠更换 run_id 隔离。新夹具以安装了正式结构的空模板为每个测试建立独立库，限定在验证通过的实验集群。实验账号映射只替换 SQL 中的登录名，保留准入、授权与生命周期判断。

| 失败用例 | 主要根因与复测 |
| --- | --- |
| publication_lease_replay_and_rollback | 旧 EAV 读头与 SLIM 字节协议不符。验证 live 规范 JSON、独立 jsonb 快照、并发同 nonce、删档标志、事务撤销与 outbox。仅当首个真实子提交指向确定的空收据时允许取回序号 0，该收据没有成绩。 |
| writers_and_locks | 前例的全局成绩残留。独库后锁谱不生成新成绩，手动检查点额外计一次。 |
| play_count_advances_once_when_pb_unchanged | **主线真实缺陷**。隔离后 1、1、2、2 仍产生 4 份历史。当前投影补 NULL、规范化 ID，与上游稀疏行不同。用同一来源锁下最近一次完整原始提交核对业务字段，复测只有 2 次历史和 2 条 outbox。 |
| independent_pipe_writer | 旧夹具将任意空格排版当作读回协议。使用完整规范字节验证独立管道暂存、发布后与 live 三份内容逐字节一致。 |
| binding_and_token | SLIM 回读是整数 ID 和完整计数列。核对全部字段，保留绑定与撤权断言。 |
| native_wahlap_and_merged_bind | 旧 merge_input 已退役。核对当前合并来源类型及精确成员拓扑。 |
| verified_promotion_reuses_imported_history | 旧导入只写 EAV。复跑旧导入、提升、真实 SLIM 迁移、读取与更新，核父提交、历史及隔离后的提升拒绝。 |
| sync_fence_survives_interruption | 前例数据污染。独库验证中止后原有回执和同步栅栏。 |
| private_source_writer_reproves_owner_and_developer | 历史共享。独库复核拥有者及开发者授权，保持拒绝路径。 |
| daily_namespace_shared_write_and_readonly | 缺少现行 daily_measurement 策略及样例隔离。复核共享写、只读拒绝。 |
| hiroba_writer_concurrent_admission | 跨例已有历史。四并发只允许一次，验新历史和来源。 |
| trusted_current_excludes_deletions_and_incomplete_history | 分开验证旧封存读权与 SLIM 新收据。无归属旧删除文件须阻止迁移，另用已知归属的合成删除包验证迁后排除。原始 SHA、时间、不可见历史、无授权写入、跨用户读、撤权均有断言。覆盖未绑定合并准入异常转换。 |
| tombstone_blocks_implicit_reacquisition_and_measurements | **主线真实缺陷**。SLIM 冲突未按 Publication API 报错。明确转换为 PublicationError，复核原分、日测量和公共令牌不可写。 |
| daily_pipe_returns_current_pg_namespace | 缺 SLIM 日测量 SQL。核独立进程全量、窗口、空窗口和只读查询。 |
| bearer_preserves_unarchived_score_and_reproves_grant | **主线真实缺陷与旧夹具并存**。拒绝无效 JSON、重复键、非有限数字和 null 伪删除。独立历史补档保留父指针及源 SHA，不推进当前序号。撤权发生在乐观读取后仍拒绝。 |
| trend_retains_frozen_day_after_snapshot_retention | 日测量策略过时。复核冻结日期不随成绩快照清理丢失。 |
| batch_and_single_select_the_same_current_with_alias_and_extensions | 旧接口需要已提升的历史 EAV 数据。用原导入和提升运行原批量、单条、别名、扩展字段、拒绝 delta 断言，另测 SLIM 等价读。 |
| current_chart_samples_ignore_identity_multipliers_and_exclude_self | **主线真实缺陷与旧夹具并存**。归并重复行后冲突证据丢失。保留原始快照，当前最佳行附 `_duplicate_chart`，冲突谱不计可信同伴。原分位数、人数及各项排除计数全部通过。 |
| hiroba_complete_snapshot_or_no_write | 631 条合成成绩原先只有 1 张所属目录。补齐合成目录后核对全部行、不完整返回时的旧分、快照和计数均不变。 |

新增反例还覆盖两次相同稀疏成绩、冲突消解、变动仅出现在未选中行、选项变化、来源切换、计数重置、布尔值冒充 0、真增量与完整父快照。常规写入的 current 始终是完整提交，历史文件可为增量。查父收据先用现有主键，显式增量旧收据以 `partialCurrent` 标明，缺失字段不能推断为从未游玩。历史关键字不复用为所有权证明。

## 可复跑范围

使用本仓库测试依赖及 `da2_identity`，`PYTHONPATH` 包含仓库根目录、`packages/taiko-application/src` 与 `packages/python-memory-runtime`。在实验 PG16 设置 `DA2_TEST_SOCKET`、`DA2_TEST_PORT`、`DA2_TEST_DB` 和 `TAIKO_ALLOW_TEST_DB_MUTATION=1`，该库由临时集群的 `da2_admin` 管理。将 `DA2_SLIM_TEST_DSN` 指向同一套专用集群，设置私有 `QA_RUN_TMPDIR` 与 `QA_EVIDENCE_DIR`，使用 `SourceHanSansCN-Medium.otf`。勿传入生产 DSN 或真实玩家目录。

```bash
python -m pytest -q -rs --tb=short --show-capture=no \
  tests/da2/test_{runtime_score,compute_pg,postgres,score,score_state,shards,slim_backfill,slim_dependency_hash}.py \
  tests/recommendation_pilot/test_{specialist_direction,full_specialist,specialist_round3,nearest_equivalence,batch_r21,presentation_r21,recap_r21,r3_display_capacity,owner_display_boundary,r3_facts,p2_specialist,outcomes_r21,unified_publication_r21,r3_prediction_reuse}.py
```

实测 184 通过，2,592 个子测试通过，0 失败，0 跳过。另撤去两个 QA 目录环境变量复跑 `test_compute_pg`、`test_owner_display_boundary` 与 `test_specialist_direction` 共 19 项全部通过。角色和升级路径的整体验收见数据库报告。
