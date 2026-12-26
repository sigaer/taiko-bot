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

实测 187 通过，2,592 个子测试通过，0 失败，0 跳过。另撤去两个 QA 目录环境变量复跑 `test_compute_pg`、`test_owner_display_boundary` 与 `test_specialist_direction` 共 19 项全部通过。角色和升级路径的整体验收见[数据库报告](r2-round3-database.md)。

## 集成后复审

- 旧事件没有 `practice_spec` 的历史页在新增自主练习标签后出现 KeyError。原 Owner 边界测试未新增该字段。渲染器恢复旧事件的通用标签后，上面的 187 项和 2,592 个子测试再跑全过。
- Hiroba 同一源提交有原始提交、历史 jsonb、当时实时视图三种摘要。按主键先核当前和最近父对象，仍逐项检查来源、提交或父提交、逻辑对象及摘要。更早的别名走原校验。反例包含两账号复用同一提交号、错误摘要、后续提交冒充、篡改提交号、历史文件冒充当前、错误父边、两代之前的实时对象。当前页可只读实时投影，回归测试让历史扫描函数一经调用即报错，另行核对默认完整清单和各字段完全一致。
- 旧版 SLIM 可能在原始提交保留重复行，当前却只留下一个胜出行。新提交标明已检重。读取未标明的当前头时按来源及快照主键核对字节数、SHA-256 与提交号，只取识别冲突需要的行标识，不改历史记录。新增旧头篡改、当前增量及全量快照区分用例。`test_score_state` 的调用计数包装同步转发新的命名参数，另断言默认仍读取完整历史。
- 额外跑 `tests/da2/test_growth_postgres.py`、`test_growth_acceptance.py`、`test_makina_r2_migration.py`、`test_makina_r2b_delivery.py` 时，最初 21 通过，两项取消后检查会话锁失败。主线、第一轮及第二轮的会话锁代码相同。实验直连关闭客户端后，服务端有短暂异步退出窗口。前后台、成功和取消各 100 次立即查 `pg_locks`，本次 main 有 164/400 次尚未退出，修前候选 156/400，每次后续查询都确认释放。这是窗口抽样，不能当作线上请求失败率。正式连接池已有 `DISCARD ALL` 兜底。
- 修复后在独占计算连接上释放该会话的 advisory locks，包含未完成的前台排队。继续保留连接回收，断连时返回原始取消异常。相同 400 次立即检查没有残留。新增前台和后台真实并发争用、断连后的原异常和再次获取，原来两项立即断言保持不变。

```bash
python -m pytest -q -rs --tb=short --show-capture=no \
  tests/da2/test_{growth_postgres,growth_acceptance,makina_r2_migration,makina_r2b_delivery,portfolio_slot}.py \
  tests/recommendation_pilot/test_recommendation_speed_name.py
```

以上附加组实测 34 通过，无失败或跳过。合成样例以外的当前线上成绩、QQ 会话均未参与测试。

## 调度、目录和手动存档复查

扩大范围后又查到两处独立的主线夹具问题和一处稀疏存档重复识别问题。

- `test_control_schedule::test_local_publication_only` 在 main 和第二轮单独运行均为同组 2 过 1 败。未提供 dojo 与 _meta 的旧对象读回时，SLIM 规范视图会补两个空值。保留完整输入的严格相等断言，并额外原样提交旧稀疏对象，核对数据库中原件与输入完全相等、规范视图各字段精确一致。未标为 full 的对象依旧不能作完整原始成绩使用。
- 同一手动检查点重复提交，对照文件后端，PG 误把未变化的稀疏行再次写入歌曲增量。现在仅允许在同源独占租约内按当前提交键核对手动检查点是否完全相等。无权取回旧提交、其他账号或 delta 作为完整成绩。两种后端提交 8、8、9、9 后均保留四个检查点，只有第 1、3 次包含变化行，日能力的重复标志依次为假、真、假、真。没有改自动成绩授权、完备性或奖励判定。
- `test_control_dispatch::test_pinned_router_startup_without_file_backend` 需要 `sakura_command_routing`。本次以已校验的旧包副本中 0.1.6 的单一依赖模块在隔离目录运行。main 与第二轮均为同组 2 过 1 败，缺少 SLIM 歌曲表。补齐正式结构后进一步发现旧别名未进入共享目录。改为使用项目现有的初始化夹具及别名写入接口。保留真实路由子进程、全名、别名和本地数据库禁用断言。
- 下组在独立网络命名空间仅启用本机回环，用于退役 HTTP 接口拒绝外部伪造身份的本机测试。无外部网络。使用与上文相同的临时 PG 和 QA 环境。正式路由依赖须已安装或在测试导入路径。首次遗漏依赖触发的跳过、未启用回环导致的连接失败均已复核消除。

```bash
python -m pytest -q -rs --tb=short --show-capture=no \
  tests/da2/test_{wave2,catalog_integrity,catalog_outage,title_publication,groupmate,control_schedule,control_dispatch}.py \
  tests/server/test_publication_sync.py
```

本组 47 项和 20 个子测试通过，零失败、零跳过。调整检查点后重新跑上面的 187 项和 2,592 个子测试，全部通过。

## 绑定教程、账号与上游来源

追加检查 QQ 绑定教程及 Hiroba 登录和同步入口。与年度统计的离线测试分三个进程运行，各自保留原来的访问保护。混在同一个 pytest 进程时，离线套件的全局保护会阻止服务端导入时调用 `ldconfig -p` 寻找本机 zstd。分开后所有进程都在无网络命名空间内运行，仍禁止外部访问。

主线 `7aa8c76` 的 [test_bind_input_rules](../../tests/lifecycle/test_bind_input_rules.py) 与本轮补查前相同。没有挂载教程图时，预填 ID 的空输入测试报找不到文件。用临时生成的 16×8 PNG 放进导出的主线目录，还是同组 33 过 1 败。主线从 `7d52d49` 起会读取文件并向发送器传递字节，旧夹具比较的是文件路径。现在先校验相对路径与正式挂载位置完全一致，再用临时 PNG 核对发送字节、原始事件、命令入口、提示语及全部键盘参数。未改绑定处理、发送代码和实际图片。

```bash
export PYTHONPATH="$PWD:$PWD/tests/lifecycle:$PWD/tests/server:$PWD/packages/taiko-application/src:$PWD/packages/python-memory-runtime"
python -m pytest -q -rs --tb=short tests/lifecycle/test_{bind_input_rules,hiroba_update_mode,binding_guard_deadline,native_hiroba_binding}.py
python -m pytest -q -rs --tb=short tests/server/test_{account_service,hiroba_parser_crowns,hiroba_source,hiroba_service_sync}.py
python -m pytest -q -rs --tb=short tests/offline/test_version_summary.py::test_userdata_storage_writes_source_and_content_metadata
```

三组分别通过 34、21、1 项，无跳过。第一组提示可选的字符串相似度扩展未安装，使用既有 Python 实现。

## 最终代码的共用调用链

在 `626f476` 上按各目录自身的保护分别运行。表中子测试是同项内的不同输入，不计入用例合计。

| 入口 | 通过 | 说明 |
|---|---:|---|
| `tests/offline/test_{catalog_identity,regional_progress}.py` | 31 | 曲目别名、国服和海外谱面可用性 |
| `tests/server/test_native_binding_metadata.py` | 21 | 绑定信息作用域、实际命令与冻结数据对象对照 |
| `tests/legacy_host/test_taikorec_hints.py` | 3 | 推荐前置提示，未接触真实数据 |
| `tests/performance/test_{progress_scheduling,qq_delivery_probe,render_executor}.py` | 51，子测试 6 | 进度调度、已安装 QQ 适配器的模拟响应和绘图执行器 |
| `tests/da2/test_{maintenance,maintenance_edge,local_recovery}.py` | 17，子测试 67 | 维护、私有 Unix 套接字上的临时 Nginx、本机读取与恢复 |
| `tests/performance/test_bxx_summary.py` | 20 | 旧指标及合并成绩读取、历史不可用、同日复测、实际绘图、读取端和独立写入端 |

第一次只把候选源码加入模块路径，QQ 的 `test_inventory_uses_installed_api_signatures` 拿不到 `taiko-bot` 的安装版本，50 项通过、1 项失败。按[制品复核](r2-round3-packaging.md)把安装包的 `bot` 目录和原有依赖一起放进模块路径，读取真实实验版本 `99.0.2` 后重跑本组全部 51 项通过。未模拟包版本。旧提示有一次可选相似度加速告警，适配器有 8 次 Pydantic `dict` 弃用告警。

Bxx 使用[原生成器](../../scripts/performance/fixtures.py)在临时目录生成 14 个合成账号。仅选用公开曲库字段与绘制需要的七类静态素材，通过私有挂载只读复用素材，屏蔽生产根目录并禁用外网。`prepare`、`finalize` 后 `verify` 核对 14 个账号与 6,976 个资源文件，工作目录及 `TAIKO_{RUNTIME,BOT,CENTER,OFFLINE}_ROOT` 均指向该临时目录。上述六组最终均无失败或跳过，不把不同批次重跑的相同检查相加。

## 最终应用的共用链路复测

在 `f164c1db1aeccce28e9b932d83be9bc2e977ff4d` 重新建立三组独立实验数据库，外部网络隔离，只开启各自的回环接口。三组均零失败、零跳过。[运行范围和分组](r2-round3-tests.md#实际执行组)使用本次数据。耗时包含与整套回归和合成账号模拟同时运行的影响，不用于比较性能。

| 共用范围 | 总结果 | 用时 |
|---|---|---:|
| 上文 8 个 DA2 文件及 14 个推荐文件，含原先跳过的 9 项、Owner 展示和成绩状态 | 187 通过，2,592 个子测试通过 | 193.35 秒 |
| 增长、旧迁移、投递、推荐槽和速度名 | 35 通过 | 72.55 秒 |
| 调度、目录、发行与同步 | 47 通过，20 个子测试通过 | 17.54 秒 |

较前面的 34 项附加组，多了 [PG 返回行的名称和业务类型核对](../../tests/da2/test_growth_postgres.py)。优化增长库结果行的内部表示后，核对重名列和空值、按列名或位置取值、隐藏的分区列、整数汇总类型、分次读出及耗尽时的行为。
