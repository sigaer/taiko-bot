# DA2 曲库与成绩六表精简：实现、隔离验证、切换与回滚

2026-12-18，Bot #33 / Viewer #61，分支均为 `migration/da2-postgresql`。隔离验证完成后，同日在生产执行了六表切换：生产 Bot `0.48.2`、Viewer `1.28.31`，旧表与旧 release 产物保留，未删除旧数据。生产切换过程、当次计数、失败修复、遗留项与回滚边界见 [da2-production-cutover-20261218.md](da2-production-cutover-20261218.md)。以下保留实现与隔离验证记录；§7 的生产执行结果以专文为准。

本文件对应本轮产物：

- 目标模型：`da2_slim` 六表（`song`、`chart`、`song_external_id`、`score_source`、`score_snapshot`、`chart_score`）。
- 逐字段处置：`docs/da2-slim-field-disposition.csv`（增加实际 SQL/视图/函数、后台任务、缓存/API、共享范围、实现与验证列）。
- 迁移程序与验证工具：`da2/slim/`。
- OurTaiko 当前态交接：`scripts/ourtaiko_handoff/`。
- Viewer 契约：`taiko-forum` 分支的 `catalog.ts`、`constants.ts`、`publication-catalog.ts`、`admin-catalog.ts`。

> 重要口径：旧库 `score.source.current_present=true` 不等于旧读者认可的“有效当前文档”。旧 `CURRENT_DOCUMENTS` 还要求有效 head/current seal、verified partition、非墓碑等条件。隔离库快照中 `current_present=true` 有 2,041 个来源，但旧读者实际只认 1,843 个当前文档；其余 198 个为带 current seal 的 managed 行。迁移按旧读者结果搬迁当前态，并把没有有效当前的来源身份保留为排除证据。生产 live 核对时点不同，数字略有变化；切换时必须用当时的 live 数据重算，不能直接套用本文件的 QA 数字。

>
> **2026-12-18 更正**：“旧读者实际只认 1,843 个、其余 198 个为带 current seal 的 managed 行”不成立。这 198 个来源的封印已被原生更新取代，旧运行时角色经 `active_seal` 策略读的是 head；迁移与验证跑在管理连接上、策略不生效，才把它们算成无有效当前。根因、修正规则与补迁见 [da2-slim-superseded-seal-backfill-20261218.md](da2-slim-superseded-seal-backfill-20261218.md)。下文所有 1,843 / 229 / 1,475 / 538 口径均受此影响。

## 1. 生产只读核对

生产 PostgreSQL 16.16，socket `/run/taiko-da2-pg:55432`，库 `taiko_da2`，当前 run `f7871147-2b02-4316-a7df-3dd104669a0f`。本轮只执行 SELECT / `pg_get_*`，没有生产写入。

### 1.1 旧表盘点

| 域 / 旧表 | QA 快照计数 | 当前处置 | 退出条件 |
| --- | ---: | --- | --- |
| `catalog.dataset` | 33 个数据集 | 歌曲/raw 行退出，非歌曲数据集保留共享 | 非歌曲数据集消费者清零后才能整表退出 |
| `catalog.item` | 28,143 行 | 歌曲行退出，非歌曲数据集行保留 | 所有使用的属性有明确去向 |
| `catalog.release` | 运行级同步状态 | 保留共享；新发布函数把 core revision 纳入缓存键 | 不再有依赖 release/run 的业务读取 |
| `catalog.migration_run` | 运行台账 | 保留 catalog 域运行基础设施 | 其他 catalog 数据集仍使用 |
| `catalog.song_alias` | 93 条 legacy 映射 | 映射迁到 `song_external_id(namespace=legacy)`，旧表停止运行读取 | 旧导出/旧函数/回滚窗口结束 |
| `score.source` | QA 4,109 行（含 manifest 2,068） | 当前来源迁到 `score_source`；无有效当前的来源身份标为 excluded | 所有活跃消费者改用 `score_source`；旧 FKs 清理 |
| `score.head` | 737 行 | 当前凭据并入 snapshot origin；旧读者退出运行路径 | 当前读取不再使用 |
| `score.commit_record` | 1,824 行 | 提交/请求/依赖身份并入 snapshot origin | 旧发布工具退出 |
| `score.current_seal` | 1,502 行 | 一次性验证 current_only/旧当前选择；新运行不再依赖 | 旧 reader/旧策略清理 |
| `score.observation` | 29,466 行 | 有效当前来源的 28,244 条观察进入 `score_snapshot`；其余属于排除来源，留在旧表取证 | 旧表备份/取证窗口结束 |
| `score.history_snapshot` | 49,045 行 | 有效当前来源的 28,667 条恢复历史进入 snapshot；其余留在旧表取证 | 同上 |
| `score.history_recovery` | QA 1,502 行 | 有效当前来源的 1,304 行来源信息进入 snapshot origin | 同上 |
| `score.raw_record` | 16,631 行 | 有效当前来源的原始观察解析后进入 snapshot；旧字节不进入常用模型 | 不再要求旧字节文件恢复 |
| `score.material` | 25,205 行 | 逻辑名/原始时间进入 snapshot origin；不再保留材料索引 | 无材料消费者 |
| `score.document_key` | 运行文档索引 | 当前成绩直接由 source/chart 定位；退出运行路径 | 旧 EAV 读退出 |
| `score.chart_score_compact` | 4,561,003 行 | 当前有效来源的当前成绩迁到 `chart_score`；旧表作回滚/取证 | 旧读写/导出退出 |
| `score.field_value_compact` | 2,490,892 行 | 当前文档还原为 source/chart 具名扩展；旧表作回滚/取证 | EAV 还原器退出 |
| `score.native_origin` | 201 行 | 来源身份进入 snapshot origin；退出运行路径 | 旧 admission/导出退出 |
| `score.tombstone` | 2 行 | 删除/可见性进入 source.extra + snapshot.origin；旧 admission 不再读取 | 旧删除/旧上传窗口结束 |
| `score.partition` | 运行分区 | **保留为运行基础设施**；尚未达到“无运行期校验依赖”的退出条件 | score 域会话校验、daily measurement 运行范围仍需它 |
| `score.migration_run` | 运行台账 | **保留为运行基础设施**；当前来源不再以 run_id 作为业务主键 | score 域仍使用运行台账 |

另外记录了 `score.deleted_bundle=0`、`score.deleted_file=0`、`score.source_gap=1,676`。迁移程序在 `deleted_file` 非空时拒绝执行，避免静默丢失删除证据；`source_gap`/`merge_input` 是旧迁移证据，随旧表退出。

### 1.2 旧来源形态与当前选择

QA 快照的旧来源：

- `current_present=true`：2,041 行（managed 737、current_only 1,304）。
- 旧有效当前文档：1,843 个（managed 539、current_only 1,304）。
- 无有效当前的来源身份：229 个——198 个带 `current_seal` 的 managed 行，加 31 个只在旧 manifest run 出现的身份。
- 全库去重旧来源身份：2,072 个。

生产 live 只读核对（同一轮稍后）显示：`current_present=true` 2,042 行（managed 741、current_only 1,301），旧有效当前 1,841 个，去重旧来源身份 2,073 个。两处差异来自不同时点和来源状态变化；切换时必须重新运行迁移并核对当次报告。

迁移把 229 个无有效当前身份写入 `score_source`，带：

```json
{"current_present": false, "excluded": true,
 "exclusion_reason": "legacy-source-without-verified-current",
 "legacy_kinds": ["managed"]}
```

因此 `da2_slim.admit_source` 不再调用旧 `score.has_prior_score`：旧 source 身份已迁成当前或 excluded 行，新来源只有在旧注册中完全没有身份时才创建。`score.manual_command` 也不再读取旧 `deleted_bundle`。旧 `has_prior_score` 函数仍保留供回滚/旧工具使用，但不属于新 admission 链路。

### 1.3 实际消费者与共享范围

- 曲库读取：Bot `da2/catalog.py` 的 `read/stamp/aliases/v2_snapshot` 已使用核心；Viewer `catalog.ts`、`constants.ts`、`publication-catalog.ts` 已从 `da2_slim` 生成 public song dataset 和 view；`admin-catalog.ts` 的 song 发布改走 `catalog.publish_admin_songs`。
- 非歌曲数据集仍留在 `catalog.dataset/item`：`rating_structured_with_ids.json`、`constants_id_v2.csv`、标题目录、`song_alias.json`（搜索别名，**不是**旧 `catalog.song_alias` 表）、`ourtaiko_charts.json`、城市/地区/进度补充等。`catalog.dataset/item` 不能整表删除。
- 成绩读取/写入：`da2/read_worker.py`、`da2/runtime_score.py`、`da2/score_history.py`、`da2/runtime_score_binding.py`、`da2/score_wakeup.py`、`da2/events.py`、`da2/ops/publication_pump.py` 已切到核心。旧 `score.head/seal/EAV` 链不再参与当前读。
- 推荐/历史：`taiko_bot/portfolio/pg_cohort.py` 使用 `score_source` + `daily_measurement` + `da2_slim.chart_score`；`taiko_bot/runtime/player/center/daily_ability.py` 的 source ref 优先使用 `lastSnapshotKey`；`taiko_bot/portfolio/viewer_read.py` 的 commit/sequence 校验改查 snapshot origin。
- 同步/发布：`da2/ops/official_titles.py` 和 `da2/catalog_daily.py` 使用 `catalog.publish_daily_slim`；`catalog.append_chart_registry` 改从核心生成谱面注册；`catalog.refresh_growth_model_slim` 使用 core revision。
- 自动推荐/每日测量所需的 `score.daily_measurement` 仍保留（运行范围和 payload 属于推荐域）。本轮把其来源 FK 从旧 `score.source` 改为 `da2_slim.score_source`，并移除依赖旧 `current_seal` 的 restrictive 策略；详细见 §4.2 与 §6.5。
- 账号/绑定/权限/生命周期：`principal`、`identity`、`score.public_score_tokens`、`score.taiko_source_lifecycle` 等保留原域，不并入六表。admission 复用原有 owner/binding 判定。
- `score.partition`、`score.migration_run`、`score.web_song_locks`、growth/recommendation/batch/token 表仍是独立域或运行基础设施；不能按“六表”名义删除。

## 2. 目标模型

实际可执行 DDL：`da2/slim/sql/schema.sql`，安装入口：`da2/slim/install.py`。六表共 40 列、6 个外键：

- `da2_slim.song`：`id` PK，`title` NOT NULL，`title_jp`，`extra` jsonb。
- `da2_slim.chart`：`id` identity PK，`song_id` FK，`course`/`side`/`stars`/`notes`/`rating_constant`/`extra`，唯一 `(song_id,course,side)`。
- `da2_slim.song_external_id`：`namespace`/`external_id`/`song_id`，PK `(namespace,external_id)`。
- `da2_slim.score_source`：`id` PK，`kind` real/manual/merged，`region` cn/overseas/unknown，`last_snapshot_key`，`extra`；复合 FK 指向 `score_snapshot(source_id,snapshot_key)`。
- `da2_slim.score_snapshot`：`(source_id,snapshot_key)` PK，`kind` full/delta/unknown，`observed_at`，`stored_at`，`payload`；FK 指向 `score_source`。
- `da2_slim.chart_score`：`(source_id,chart_id)` PK，11 个成绩器列，`extra` jsonb；FK 指向 `score_source`、`chart`；按 `(chart_id,source_id)` 建反向索引。

`chart.extra` 承载 `ourtaiko` 资源映射、`source_stars`、谱面数组和 `ourtaiko_difficulty`；`chart_score.extra` 承载日期、模式、Hiroba、选项等具名字段；`score_source.extra` 承载 profile/achievement/dojo/meta 及 `current_present`/`deleted`/`excluded`；`score_snapshot.payload.origin` 保留旧逻辑名、提交、顺序、原始来源摘要、观察/恢复/删除元信息。完整业务接口不再把整行塞回 JSONB。

权限/所有者：

- schema/表由 `da2_score_owner` 拥有；`da2_score_app` 读写来源/快照/当前成绩并读曲库；`da2_catalog_app`/`da2_catalog_loader`/`da2_catalog_owner` 读写曲库行；`da2_catalog_owner` 另可读 `chart_score` 并执行 admin 发布函数。
- `PUBLIC` 无 schema/table ACL。权限矩阵在隔离库由自测查询验证。
- 保留原函数所有者：`score.admit_wahlap` 与 `catalog.append_chart_registry` 在旧库属于 `taiko_db_admin`（跨域读取/写入所需）；替换函数时不能强行改为 `da2_score_owner`。`catalog.publish_admin_songs` 新函数由 `da2_catalog_owner` 拥有。
- 逐字段处置见附件式 CSV 的追加列；其中 `catalog.song_alias` 表与仍保留的 `song_alias.json` 搜索别名数据已明确区分。

## 3. 一次性迁移

命令（隔离库）：

```bash
PGSERVICEFILE=/var/lib/taiko-da2-slim-qa/pg_service.conf \
PYTHONPATH=/root/.codex/worktrees/da2-postgresql/taiko-bot:/opt/taiko-da2/runtime/lib \
/opt/taiko-da2/bot-env/bin/python -m da2.slim.migrate \
  --service qa_db_admin \
  --run-id f7871147-2b02-4316-a7df-3dd104669a0f \
  --report /var/lib/taiko-da2-slim-qa/migration-report-final.json
```

行为：

1. 单事务，先取得 advisory lock；目标六表非空拒绝执行；先核对旧 catalog/score run 存在。
2. 读取旧 `catalog.item` 的 song_data/raw、V2 常量、OurTaiko charts、`catalog.song_alias`；从旧 `score.source/head/seal/observation/raw_record` 复用旧有效当前选择。
3. 曲库投影到 `song`/`chart`/`song_external_id`；official 冲突（当前 `tomare` 两首歌）显式报告并丢弃冲突映射，其他命名空间冲突失败。
4. 当前来源：写入 `score_source`、当前成绩行、当前观察 snapshot、历史/恢复历史 snapshot、墓碑可见性、旧 daily measurement source 引用重映射。历史读取规则复刻旧读者：managed head 历史文件、current_only 只有恢复历史、墓碑隐藏、无恢复行则忽略 history_snapshot、证明重复的 baseline 隐藏。
5. 没有有效当前的旧来源身份写入 excluded 行；删除证据 `score.deleted_file` 非空时拒绝迁移。
6. 报告包含 catalog/song/chart/external ID 计数、来源 kind/region/storage kind、当前来源数、excluded 数、unmapped、异常、snapshot 分类、旧表计数、大小和耗时。`--install` 只负责先建空 schema；`--qa-limit-sources` 仅用于一次性 QA smoke，不用于切换。

最终 QA 报告：`/var/lib/taiko-da2-slim-qa/migration-report-final.json`。本轮最终运行结果：来源 2,072（有效当前 1,843，excluded 229）；曲库 3,001 首、12,839 张谱面、4,618 个外部 ID；`core_revision=sha256:bbdf00db9566b8d225ca1da24a143bf6c5a29b89621f28c40f95309e86e4c76a`；snapshot 56,911（观察 28,244、恢复历史 28,667、删除标记 2）；chart_score 1,161,287；unmapped 24（21 个来源 551 无效曲号/难度、2 个 merged 来源 `u0_onebot_v11_2185500493` 的 song 1551、1 个 manual 来源 `983288295298310506` 的 song 955 缺 course 5）；anomaly 0；`history_baseline_suppressed=0`；耗时 678.53 秒。最终报告的 `daily_measurement_updated=0` 是因为 QA 表在前一轮已重映射 1,345 行；最终 `validate` 报告仍显示 `remapped=1345/39955`，见 §4.2、§6.7。迁移后的表大小和数据库空间见 §6.7。

## 4. 运行时接入

- `da2/slim/repository.py` 是唯一业务读写实现：当前文档直接由 `chart_score` join `chart`；写入在一个事务内更新 `chart_score`、`score_source.extra/last_snapshot_key`、`score_snapshot`，先插 snapshot 再更新 source token，避免复合 FK 违例；支持完整快照、显式增量、删除、历史可见性、expected base、幂等请求键、来源锁定。
- `da2/runtime_score.py` 是原 PublicationStore 接口的 slim 适配器：不再读写 head/seal/commit/observation/EAV；当前 manifest 由核心合成；历史 ref 来自 snapshot；删除/重试/并发由 repository 保证。`da2/score_history.py` 不再读旧 history 表。
- 历史/推荐视图：`da2/ops/publication_pump.py` 的事件观察从 snapshot origin 取 sequence；`da2/events.py` 用小的 `{"commitId","schema"}` 确定性事件载荷（旧未投递事件数为 0，切换前应再次确认）；`taiko_bot/portfolio/viewer_read.py` 的 commit/sequence 校验改 snapshot。
- 曲库缓存：Bot `catalog.stamp('song_data.json')` 与 Viewer `catalog.ts`/`publication-catalog.ts` 都用 `catalog.release.revision` 派生缓存键。迁移本身不修改 release；切换流程应在迁移后、切换服务前执行一次 worker 的空名称 `catalog.publish_daily_slim`（core_revision 来自迁移报告），把 core revision 纳入 release/growth 并让旧缓存失效。QA 已以 `taiko_worker` + `da2_catalog_app` 执行：parent `sha256:bd59197756cdddaab749d7351a944bc03b5320d5a07f8496a6b98f476d055fd6`、core 为上述 `sha256:bbdf00db...` 时，release 变为 `sha256:5244b8ced4d88ec9b9c00c07a413e773ce20119b0f40d972c8e50b3dcaf24d2e`，`growth_model.model_revision=150e49f76206cffa6f62b3cab5912c16c9c2f6d9ee2935f78e5b5b23a4af3031`。生产必须用当时 live release parent 重做。
- 每日曲库：`da2/catalog_daily.py` 的歌曲线写入 `da2_slim`，非歌曲数据集仍写 `catalog`；`official_titles.py` 走 `publish_daily_slim`；`catalog.append_chart_registry` 改读核心。

### 4.1 管理端

Viewer `publishDataset('song_data.json')` 仍编辑 merged song 文档，但调用 `catalog.publish_admin_songs(parent, rows::jsonb)`：

- 旧核心/外部 ID 冲突校验；song/chart/external ID 同事务 upsert；删除无引用的旧谱面、标记有引用的旧谱面 inactive；保留稳定 chart ID；保留 `ourtaiko` 资源映射；在事务内更新 release/growth；旧 `admin.asset_change` 记录 previous rows。
- QA 已用真实 3,001 行执行一次 title/level 修改再恢复，确认 title、chart stars、chart_count 恢复；admin 函数与所有权在隔离库验证。
- Viewer `catalogDataset('song_data.json')` 返回核心生成的 compact JSON bytes 的 SHA-256（与 public manifest 的 `sha256` 同一内容摘要），developer API 的 `songRevision` 保持“song data 内容摘要”语义；admin 并发检查单独使用关联的 release revision。该改动只做 TS 语法检查，未做完整 Nuxt/HTTP 验收。
- Viewer 仍是客户端静态文件/CDN 缓存链；TS 只做语法检查（Node strip-types），未在缺少 node_modules 的环境做完整 Nuxt build。切换前必须完成正式构建验证。

### 4.2 每日测量适配（消费域最小改动）

`score.daily_measurement` 不是六表之一，但它是推荐/每日能力值的现有消费者，原 FK 指向 `score.source` 且策略依赖 current_seal。新 `da2/slim/sql/daily_measurement.sql` 在迁移后执行：

- 旧复合 FK 改为 `source_id -> da2_slim.score_source(id) ON DELETE CASCADE`；
- 去掉依赖旧 seal 的 restrictive policy；保留 `pinned_run` 和 loader，应用侧 permissive policy 只按当前 `taiko.run_id`；
- 写入路径仍使用 run/partition/source 作为档案范围，但不再需要旧 source/partition/current_seal。

QA 执行结果：首次完整迁移（`/var/lib/taiko-da2-slim-qa/migration-report.json`）重映射了 1,345 行 `score.daily_measurement`；最终重跑报告 `daily_measurement_updated=0`，因为 QA 的每日测量表已在前一轮重映射（幂等）。最终 `validation-report-final.json` 的 `daily_measurements` 为 `remapped=1345,total=39955`；`validate_cohort` 比较新旧最新 rating 为 538/538 完全相等（见 §6.4）。生产第一次迁移应在报告中记录该重映射数量；若干净生产库为 0，需要按 §6.7 的排查点检查旧 payload 的 source/bxx.source 引用。

因此推荐档案可在新 admission 的新来源上正常写入；`da2.slim.selftest` 的 `adapter.daily_archive` 已在新 FK/策略下写入成功，source 删除后每日测量行经 FK cascade 清零。完整上线仍需把六表之外推荐域的 run/partition 治理纳入后续清理，不能在本轮宣称其旧模型已删。

## 5. OurTaiko 交接

> 2026-12-20 起本节描述的 `ourtaiko-current-v1` 文件包和导入器已被单个迁移文件取代，现行做法见 [ourtaiko-handoff.md](ourtaiko-handoff.md)。以下保留为切换当时的记录。

文件格式 `ourtaiko-current-v1`：`manifest.json` + `song.jsonl`、`chart.jsonl`、`song_external_id.jsonl`、`score_source.jsonl`、`chart_score.jsonl`，可选 `owners.json`。默认只导 source 当前态，不导 `score_snapshot`，不导 `last_snapshot_key`、凭据、profile 之外的非 allowlist 属性；用户映射必须显式给出，缺失当前来源直接失败；无 owners 为 catalog-only。

导入契约：

- 目标五表参考 DDL 在 `scripts/ourtaiko_handoff/schema.sql`；target 歌曲必须已存在，并通过 target `song_external_id` 映射。没有 mapping、mapping 不唯一（同一 source song 对多个 target song）、或 chart 自然键冲突时，整笔事务回滚并输出 report + unmatched CSV。
- 使用临时 staging，不保留 batch 表；同一 bundle 重跑按自然键更新，不重新建曲库；只删除“本次导入来源”在当前 bundle 中已不存在的 chart_score，不默认清空目标其他来源。
- `score_source.extra` 仅保留 `writer_source`；`source_owner` 是目标侧账户映射，不进入我方曲库/成绩核心。

真实数据发现：本轮 3,001 首、12,839 张谱面、4,618 个外部 ID。歌曲 **101627（KAИNABI）没有任何 legacy/ourtaiko/nijiiro/official 外部 ID**，并有 4 张谱面。未修改的真实 bundle 会按契约整笔拒绝，报告中是 `song no_external_identity` + 4 个 `chart unmatched_target_song`；目标表未被写入。最终迁移后又重新导出到 `/var/lib/taiko-da2-slim-qa/handoff-export-final`：计数仍为 song 3001、chart 12839、song_external_id 4618、score_source 4、chart_score 318、owners 4；真实 bundle 再次导入 `ourtaiko_handoff` 仍被拒绝（5 issues，退出码 2），目标未写入。

为验证成功路径，在测试专用 bundle 中额外加入 `da2:101627`（稳定内部 ID 命名空间）并在 target 预置映射后，完整导入成功；同 bundle 重跑 chart/chart_score 校验和不变；删除一条 current score 后重导只删除该来源对应旧行；人为制造一个 source song 对应两个 target song 时按契约拒绝并给出 ambiguity 报告。相关 QA 文件在 `/var/lib/taiko-da2-slim-qa/`（`handoff-export-final/`、`handoff-reject-final.json`、`ourtaiko-import-report.json` 等）。**生产交接前仍需解决 101627 的外部身份映射，或由双方确认是否允许使用内部 ID namespace；本轮没有偷偷改这个真实缺口。**

## 6. 隔离环境验证

> 本节“本轮”指 2026-12-18 生产切换前的隔离验证；生产当次迁移、验证、冷启动和遗留项见[生产切换记录](da2-production-cutover-20261218.md)。

环境：独立 PostgreSQL 集群 `/var/lib/taiko-da2-slim-qa`，socket `/tmp/taiko-da2-slim-qa`，端口 55439，库 `taiko_da2`，从生产只读 dump 恢复。QA target 库 `ourtaiko_target` 及其五表 schema 用于导入验证。QA 与生产隔离，所有写入均在 QA。

### 6.1 有效当前成绩

`da2.slim.validate` 对旧 `CURRENT_DOCUMENTS` 与 `da2_slim.current_sources` 的每个来源逐行比较旧 EAV/compact 还原结果与直接 `chart_score` 投影：

- 1843 / 1843 个旧有效当前来源成功比较，失败 0；root 字段差异 0；成绩字段差异 0；新/旧 extra rows 0。
- 旧当前文档有 24 行无法映射到曲库，全部在迁移报告中逐行记录，并被验证列为 `expected_unmapped_rows=24`、`unexpected_missing=[]`：21 行为来源 551 的 `invalid_song_or_course`；2 行为 merged 来源 `u0_onebot_v11_2185500493` 的 song 1551（level 4/5，song 不存在）；1 行为 manual 来源 `983288295298310506` 的 song 955（level 5，歌曲存在但没有 course 5 谱面，`missing_catalog_chart`）。这些不是静默丢失，而是迁移报告的显式 unmapped 清单；后续如补齐映射，需要单独导入。
- 迁移后的当前 source 数 1843；旧 `score.source.current_present` 2,041 并不等于有效当前数（见 §1.2）。
- 源身份总量 2,072（1843 当前 + 229 excluded）；验证源身份集合无遗漏/多余；旧 `catalog.song_alias` 93 条与 `song_external_id(namespace=legacy)` 一致（`alias_match=true,alias_count=93`）。
- observation snapshot 抽查 50/50 相等、recovered 抽查 50/50 相等；旧 observation 29,466 → 迁移 28,244，旧 recovered 49,045 → 迁移 28,667，旧 history_recovery 1,502 → 迁移 1,304，旧 tombstone 2 → 删除标记 2。排除来源的观察/历史未进入新当前源。
- excluded 公共 token 已实测被拒：source `10010965` 返回 `excluded source`；有效当前 public token 的 source `047664547711` 返回 `real`。完整 admission/owner 结果见 `/var/lib/taiko-da2-slim-qa/admission-validation-final.json`。

### 6.2 曲库视图

`da2_slim.song_data_item` / `song_raw_item` 与 Python 投影逐行完全一致（3,001 首，无 missing/extra）；两套接口都从六表生成。最终迁移数据对旧 `song_data.json` / `song_data_raw.json` 的差异按字段分类：

- merged：3,001 行，无 ID missing/extra；字段差异仅 7 个：`level_5` 3 首（旧 `0` → 新 `"-"`，song 900/1224/1430）、`song_name` 2 首（旧值带首尾空格 → trim，song 1190/1390）、`official_id` 2 首（official `tomare` 冲突，100984/101619 的冲突映射被显式丢弃）。全 null 的 roll/balloon 数组经统一容器规范化后与旧 merged 输出一致，不再构成差异。
- raw：3,001 行，无 ID missing/extra；字段差异计数为 `arcade_availability=3001`、`ourtaiko_difficulties=2990`、`level_5=863`、`type=113`、`song_name=56`、`max_combo=4`、`official_id=4`、`audio_path=2`、`subtitle=2`、`tja_path=2`、`balloon_num=5`、`balloons=5`、`roll_time=5`、`roll_times=5`。其中 `arcade_availability`/`ourtaiko_difficulties` 是旧 raw 独立字段不再重复写入；title/type/placeholder 是旧 raw 独立源值与核心投影的收敛。四个数组字段的 5 首差异（song 819/829/830/1543/1544）不是容器形态差异：旧 raw 与旧 merged 的数组值本身不同（例如旧 raw 为 null、新投影有数组，或部分数值不同），新 raw 按“核心生成的兼容投影”取核心/merged 结果；该差异必须由需要旧 raw 原始值的调用方从 `song_data` 旧行或 snapshot 原文读取，不能把 raw 当第二份权威源。
- 最终视图复核：`song_data_item` / `song_raw_item` 各 3,001 行与 Python `catalogue_rows` 逐行相等（missing/extra 0，`equal=True`）；Viewer `catalog.v2_chart` 连接 `da2_slim.song` 的 6,151/6,151 行均有对应核心歌曲，无丢失。

### 6.3 历史

`da2.slim.validate_history` 按旧读者规则重放 head 历史、history_snapshot、tombstone 与 duplicate-baseline 规则，再与新的 snapshot history index 比较：

- 最终数据对比 1843 个当前来源，旧/新 history 文件数 38,272 / 38,272；名称差异 0；确定性样本 100 / 100 payload 相等（`history-validation-final.json`）。
- 有效当前来源的旧 observation 数 28,244 = 新 observation snapshot 数；旧 history_snapshot 28,667 = 新 recovered snapshot 数；旧 history_recovery 1,304 行进入 origin。排除来源的 observation/history 留在旧表，不混入新当前源。
- 新读写不查询旧 `history_recovery/history_snapshot/tombstone`；旧表继续作为回滚证据。

### 6.4 来源元数据与推荐

`da2.slim.validate_sources` 比较旧 CurrentDocument 的 writer_source、source_account、full_state、mtime/ctime、当前 digest、managed head/business 元数据与 slim source 投影；`da2.slim.validate_cohort` 比较旧 PB cohort 资格与新的 `pg_cohort` 资格、每日评分及 lock/edit 集合。最终 QA 结果：

- `validate_sources`：old/new 各 1,843 个有效当前源；digest、mtime、ctime、writer_source、source_account、managed head/business 元数据差异全部 0；`head_missing=0`、`head_mismatches=0`；`new_writer_fallback=0`、`new_account_fallback=0`。full_state 映射为 `full→full=1337`、`implicit_full→unknown=308`、`unknown→unknown=198`；旧 308 个 `writer_source=null` / `implicit_full` 在新投影中也没有 writer/account 回退，仍被旧/新的 writer 过滤排除，未造成成员扩大。
- `validate_cohort`：旧/新成员 1,475 / 1,475，missing/extra 均 0；最新每日 rating 538 / 538 完全相等；lock 集合 11 / 11 相等，manual override 集合 0 / 0 相等，mixed 集合 11 / 11 相等。QA 数据上未观察到 PB cohort 成员或 rating 行为差异；生产冻结时仍须用 live 数据重跑这两份比较。
- `pg_cohort` 仍保留 run/partition 范围内的 `daily_measurement` 读取和 `score.web_song_locks`；每日测量写入已按 §4.2 适配，旧 `score.current_seal` 不再参与。
- 推荐/PB 产出的完整算法端到端（而非数据层资格/评分）没有在本轮做生产对照；本轮验证的是数据源、成员资格、rating 与 lock/edit 集合的一致性。

### 6.5 写入、重试、并发、删除、权限

`da2.slim.selftest` 在 QA 用合成 source 覆盖：

- 完整 current 写入、相同请求键同载荷幂等、相同键异载荷拒绝、过期 expected_base 拒绝、显式增量（只改提供字段 + 删除）、历史写入/移除、当前删除、删除后旧重试不能复活。
- 两个事务竞争同一来源：后写等待超时而不是越过行锁；A 提交后 B 陈旧基线被拒，新基线成功。
- permission 矩阵（最终 `selftest-final.json`）：score_app 能读写成绩、不能改 song；catalog_app 能读写 song/chart、不能读 chart_score；catalog_owner 能写曲库；PUBLIC ACL entries 0。
- admission 最终数据实测：`score.admit_public` 有效当前 source `047664547711` 返回 `real`，excluded source `10010965` 返回 `excluded source`；`score.admit_wahlap`（source 830807）返回 `real`；`score.admit_hiroba`（source 052815832485）返回 `real`；`score.admit_merged`（source `u0_onebot_v11_2185500493`）返回 `merged`；`score.manual_command('edit',...,source 983288295298310506)` 返回 `origin=managed`。函数 owner 仍为：`admit_wahlap`/`catalog.append_chart_registry`→`taiko_db_admin`；`admit_hiroba`/`admit_merged`/`manual_command`/`viewer_lease`→`da2_score_owner`；`catalog.publish_daily_slim`/`refresh_growth_model_slim`→`da2_catalog_owner`。详见 `/var/lib/taiko-da2-slim-qa/admission-validation-final.json`。
- 曲库发布函数：最终数据以 `taiko_worker`/`da2_catalog_app` 调用 `catalog.append_chart_registry()` 插入 0（事务回滚）；`catalog.publish_daily_slim` 空名称 release/growth 刷新已提交成功（§4）；`title_catalog_cache.json` 路径在此前 QA 事务中验证并回滚；`catalog.publish_admin_songs` 用真实 3,001 行完成 title/level 修改再恢复。完整 `catalog_daily`/标题定时任务和 Viewer admin HTTP 请求未做端到端。
- `score.daily_measurement` 写入通过 `runtime_score_daily.archive` 在新 source 上验证；随后 source 删除通过新 FK 的 cascade 清掉档案。自测过程产生的合成 `qa-slim-*` source/outbox 已清除；最终 `qa-slim-%` source/outbox/daily 行均为 0。
- 当前成绩性能测试（`benchmark-final.json`）和 migration 空间/耗时见 §6.7。

### 6.6 OurTaiko

见 §5。真实 bundle 拒绝路径和测试 bundle 成功/幂等/删除/冲突路径均已在 QA target 验证；最终迁移后重新导出的真实 bundle 仍被拒绝（5 issues：101627 `no_external_identity` + 4 张谱面 `unmatched_target_song`，退出码 2）。`handoff-export-final/`、`handoff-reject-final.json`、`ourtaiko-import-report.json` 等报告保留在 `/var/lib/taiko-da2-slim-qa/`。

### 6.7 性能与空间

最终 QA 证据（均保存在 `/var/lib/taiko-da2-slim-qa/`）：`migration-report-final.json`（迁移/计数/耗时/大小）、`validation-report-final.json`（当前成绩/曲库/source identity/unmapped/daily measurement）、`history-validation-final.json`、`source-validation-final.json`、`cohort-validation-final.json`、`selftest-final.json`、`benchmark-final.json`、`upsert-validation-final.json`、`admission-validation-final.json`、`catalog-function-validation-final.json`、`handoff-export-final/manifest.json`、`handoff-reject-final.json`、`space-monitor-optimized.log`。

迁移与空间：

- 最终迁移耗时 678.53 秒；分段约为 verify_source 4.40s、catalog 7.71s、current_sources 258.83s、history_baseline_suppression 39.18s、observation_snapshots 232.42s、recovered_snapshots 109.39s、current_metadata 10.87s、daily_measurement 4.05s、excluded_sources 0.03s。
- 迁移前 `pg_database_size=6,808,353,815` 字节（6,493 MB）；空间 monitor 采样峰值 `7,051,025,431` 字节（6,724 MB，16:16:21Z）；迁移报告最终 `database=6,723 MB`。六个新表合计约 1,431 MB：song 4,040 kB、chart 10,224 kB、song_external_id 1,120 kB、score_source 5,848 kB、score_snapshot 798 MB、chart_score 612 MB。旧表和 QA 首轮迁移留下的空闲空间仍在，不能用物理库大小等同于六表体积；旧表清理后才会释放旧数据空间。
- `history_baseline_suppressed=0`；该判断使用旧表头历史候选预检（39.18s），最终迁移未因 baseline 重复抑制改写任何 snapshot 的可见性；历史名称/样本验证仍为 38,272/38,272、样本 100/100。

读取基准（`benchmark-final.json`，5 次重复，隔离单机 warm cache，不是线上 SLO）：

| 场景 | 旧路径 | 新路径 | 结果 |
| --- | ---: | ---: | --- |
| 曲库整包（Bot Python 投影） | `old_items` 531.846 ms | `new_python` 418.412 ms | 新路径约快 21% |
| 曲库整包（Viewer SQL view 首次组装） | 旧 item 读取 531.846 ms | `new_views` 1,515.822 ms | 首次全量组装约 2.85× 慢，有 release 级缓存；不等同 Bot 读取代价 |
| 当前成绩，small（1 行） | 6.205 ms | 0.489 ms | 新路径快 |
| 当前成绩，median（583 行） | 11.435 ms | 14.176 ms | 新路径慢约 2.74 ms；不是单调加速 |
| 当前成绩，p90（1,285 行） | 26.730 ms | 18.484 ms | 新路径快 |
| 当前成绩，max（1,953 行） | 29.252 ms | 29.200 ms | 基本持平 |

写入收敛与幂等（`upsert-validation-final.json`）：

- 用核心当前曲库、V2 常量、OurTaiko charts、legacy aliases 走每日投影：第一遍 3001 首/song 0 更新、external ID 0 更新、chart 18 行更新；第二遍 song/chart/external 全部 0 更新、三段摘要不变。
- 这 18 行只是 song 1548/1549/1550/101627 的 18 张谱面在 `chart.extra` 中补上四个显式 null 键（`balloons`/`balloon_num`/`roll_time`/`roll_times`）。这是“缺失键与显式 null”的容器收敛，不是成绩/曲库业务值变化；QA 数据上第一次正常曲库投影会做一次同样的 18 行更新，之后幂等。生产 live 数据以同规则观察，具体行数可能因数据不同而不同。
- 每日测量引用：最终 `validation-report-final.json` 记录 `remapped=1345,total=39955`；首次 QA 迁移报告 `daily_measurement_updated=1345`，最终重跑为 0 是已重映射的幂等结果。`cohort-validation-final.json` 的 538/538 最新 rating 相等也覆盖了该引用的业务效果。**若干净生产库的 `daily_measurement_updated` 与最终 `validate` 的 `remapped` 都是 0，应检查旧 `payload->'bxx'->>'source'` 与当前来源旧 digest 的关系，不能把“已重映射”与“无需重映射”混为一谈。**

### 6.8 未执行/未证明

- 没有生产写入、停写、服务切换、旧表删除或生产凭据使用；这些是切换阶段动作。
- 没有在缺少 node_modules 的工作区跑完整 Nuxt build/Viewer 单测；已对改动的 TS 做 strip-types 语法检查。
- 没有跑生产全量 recommendation/Makina/portfolio/每日能力值端到端；PB cohort 只做了成员/最新 rating/lock/edit 集合的数据层对照（QA 1475/1475、538/538、mixed 11/11），不是完整推荐算法验收。
- `score.partition`/`score.migration_run` 等运行基础设施尚未退出；旧 score/catalog 函数与旧数据集仍保留作回滚证据。
- 生产首次运行的 daily measurement 重映射计数、首轮曲库容器收敛（QA 为 18 行）、旧表清理后的空间回收，都依赖生产切换窗口观察。

## 7. 切换步骤（2026-12-18 已执行）

本节步骤已于 2026-12-18 在再次只读核对 live 状态和未投递事件后完成生产执行；记录、当次计数、失败修复与遗留项见 [da2-production-cutover-20261218.md](da2-production-cutover-20261218.md)。以下步骤保留为可复用检查表。

1. **准备**：构建 Bot/Viewer 新产物并验证 hash；准备旧 release 产物；确认所有源/绑定/生命周期服务健康；确认 `score.outbox` 无 pending/unknown `score.published`（本轮生产为 0）；确认 `score.deleted_file=0`、旧 source 身份与 public token 已核对；记录 release parent 和 core revision。保留旧表，不另叠整库 dump 等多层副本。
2. **停写**：按既定窗口停止 Bot/sync/worker/timer/viewer 等写入/发布服务，等待在途事务；停止每日曲库/标题任务。读取服务可在只读保护下按计划短暂保留，但必须确保没有旧模型写入。
3. **迁移**：执行 `python -m da2.slim.migrate`（生产 admin 连接、当次 run id），读取最终 report；核对当前源、excluded、unmapped、snapshots、daily measurement 和 old counts。生产干净库的 `daily_measurement_updated` 应与 `validate` 的 `remapped` 一致；如果两个都是 0，按 §6.7 排查旧 payload 引用。迁移事务失败则整笔回滚，旧表未动。
4. **装运行时**：当前空 schema 首次可先运行 `install`；`install_runtime` 必须在迁移后运行（`daily_measurement.sql` 依赖新 source 行）。它会安装 admission、catalog 适配器、song views、admin 发布函数和每日测量 FK/策略；不删除旧表。
5. **验证**：在只读事务中跑 `da2.slim.validate`、`validate_history`、`validate_sources`、`validate_cohort`；核对 public song views 与 Python 投影、权限矩阵、excluded admission、daily measurement 写入。QA 数据的结果基准是 current 1843/1843、unexpected_missing 0、history 名称 0 差异/样本 100、cohort 1475/1475、rating 538/538；生产必须用当次迁移报告的 current/excluded/unmapped 数量和 live 数据复算这些结构检查（成员/rating 数量会随数据变化）。任何元数据差异、unexpected_missing、历史名称差异或 cohort/rating 不等都先停在该步查因。
6. **刷新 release/cache**：以 worker 身份执行一次空名称 `catalog.publish_daily_slim(parent, '{}'::text[], '{}'::bytea[], NULL, core_revision)`，将 core revision 纳入 release/growth；确认成功后再启动新服务。QA 实测同一调用的 parent/release/growth 结果见 §4；生产必须使用当时 release parent 和本次迁移报告 core_revision。
7. **启动新服务**：部署/启动 Bot/Viewer 新 release；先做只读健康检查、曲库接口、当前成绩、public token 拒绝 excluded、每日测量写入和一次小范围同步/写入 smoke；确认新模型正常后再恢复业务写入。旧表不改写，不双写。第一次正常曲库投影可能按 §6.7 的规则做显式 null 容器收敛（QA 为 18 行），属预期，生产以 live 结果为准。
8. **观察**：核对 outbox/portfolio、Bot 读取、Viewer、推荐/每日档案、admin 发布、OurTaiko export；保留旧表至少一个验收窗口。

## 8. 最小短期回滚与不可宣称的部分

- **进入新写入前**：若迁移/验证/新服务启动失败，停止新服务，重启旧 release，并按旧 release 的 SQL 重新安装被替换的旧函数（尤其 admission/catalog 发布函数）；旧表一直是权威且未改，回滚无损。旧 release 产物和旧表就是最小回滚点，不额外复制整库。
- **一旦新服务接受第一笔新写入**：旧表不会收到这些写入，简单切回旧代码会丢新数据，因此不能声称无损回滚。本轮没有实现旧表反向写入/反向 apply，也未验证该能力。此时应优先修复新路径，或冻结新写入后设计专门的 reverse-export/恢复方案；旧 snapshot 保留原始观察，未来可据此实现，但不能把未验证方案当作回滚保证。
- `score.daily_measurement` 的 source 关系已改到新表；如果回滚到旧代码，需同时恢复旧 FK/策略/函数，否则旧代码/旧表组合不完整。

## 9. 旧表/旧入口退出与清理条件

本轮不删除任何旧表或旧数据集。清理必须等以下条件全部满足（2026-12-18 已按所有者要求提前清理了其中纯旧数据的 9 张成绩大表，范围与核实依据见 [da2-status.md](da2-status.md)；其余仍按下列条件）：

1. 新服务已验收，所有活跃读写/推荐/管理/交接/导出都使用六表；旧表不再被任何服务/任务/函数/缓存读取。
2. 生产已过观察窗口，确认新 admission 不依赖旧 `score.source`/`current_seal`/`tombstone`/`has_prior_score`/`deleted_bundle`；`daily_measurement` 已切到新 FK/策略；看门狗/Makina/portfolio/products 的旧读取已清理。
3. 旧表备份/证据策略明确；先核对并记录旧表最终计数，再在受控迁移中删除。建议顺序：先删旧入口函数/视图/策略（admission 旧函数、`score.daily_allowed`、旧 `catalog.publish_daily`/`refresh_growth_model`/`publish_songs`、`catalog.append_chart_registry` 旧定义、`score.has_prior_score` 等），再删旧 score 业务表、旧 `catalog.song_alias`，最后处理 `catalog.dataset/item` 里 song/raw 行；`catalog.dataset/item` 仅在所有非歌曲数据集消费者清零后才能整表处理。
4. `score.partition`/`migration_run` 的退出另立运行基础设施任务；`daily_measurement`/`web_song_locks`/token/lifecycle/growth 等独立域不能按六表名义顺带删。`catalog.dataset/item/release/migration_run` 的共享字段继续保留。
5. 清理后重新验证 `catalog.v2_chart`、公共数据接口、Bot/Viewer/推荐/后台任务/OurTaiko handoff；确认旧表空间释放且没有悬空函数/视图/权限。

## 10. 已实现、已验证、待切换

**已实现且已验证（隔离）**

- 六表 DDL、角色/外键/索引、install 与一次性迁移；最终迁移 source 2,072（当前 1,843 + excluded 229）、24 条显式 unmapped、snapshot 56,911、历史 38,272 个文件且名称 0 差异/样本 100/100、曲库 3,001/12,839/4,618；当前成绩 1,843/1,843 对比通过且 missing 24 全部 expected。
- 来源元数据：old/new 1,843，digest/mtime/ctime/writer/account/head 差异 0，无 writer/account 回退；PB cohort 1,475/1,475、rating 538/538、lock 11/11、edit 0/0、mixed 11/11；当前数据层无观测到的推荐资格/评分差异。
- 新 repository 读写、完整性/增量/删除/历史可见性/幂等/expected base/并发行锁；PublicationStore 适配器；permission matrix；public token 有效/排除、wahlap/hiroba/merged/manual 路径、函数 owner 均通过。
- Viewer 曲库读取/data view、public dataset、admin 发布函数的 SQL/函数层与 TS 语法；daily catalog/title/refresh/chart registry 函数层（完整定时任务未端到端）；每日测量新 FK/策略与写入；release 刷新和两次每日投影幂等；第一次投影 18 行显式 null 容器收敛。
- OurTaiko export（3,001/12,839/4,618/4 sources/318 scores）与真实拒绝路径；测试 bundle 成功、幂等、删除、冲突路径。
- Python 语法/编译、Viewer 改动 TS 语法检查；迁移/验证/自测/基准/空间报告均已保存。

**生产切换后仍需补齐/观察**

以下为切换前隔离阶段的未验证项，已按 2026-12-18 生产切换结果更新；逐项记录见[生产切换专文](da2-production-cutover-20261218.md)。

- 生产 live run 的迁移、停写、冷切换、artifact 构建、Node/Nuxt build、Viewer/公共 API HTTP、release/cache 刷新与数据验证已执行；切换后首次 base backup 成功；首次正常日更的核心曲库发布成功，但 `random_increment`/`catalog_ancillary` 因 1548/101627 旧投影路径问题失败，详见专文 §6.1。Bot 推荐预计算的 portfolio fingerprint 冲突已在 0.48.2 诊断后修复，真实用户写入与 precompute 已恢复。
- Viewer 完整单测/组合场景仍需补齐；生产 Node/Nuxt build 与公开 HTTP 已验证。
- 生产 PB cohort/rating 数据层、Viewer HTTP、每日测量写入/FK 已核对；完整推荐算法端到端、Makina/practice 旧消费者切换到六表、Portfolio/每日能力值全链路仍未完成。生产 practice 仍读旧 `score.business_head`，Makina catalog 仍读旧 `catalog.dataset`；portfolio/recommendation 预计算已恢复。
- 真实 101627 的 OurTaiko 外部身份映射；生产 handoff 的 target 实际映射与用户映射。
- 旧表删除、旧函数/策略清退、反向回滚/恢复方案。旧表仍保留，未清退。

**切换后仍待业务确认/处理**

- 生产 live 数据验证已完成：当前 1,841/1,841、cohort 1,472/1,472、rating 536/536、来源元数据差异 0；结果见生产专文。
- 日更 `random_increment`/`catalog_ancillary` 因 1548 旧投影空 `tja_path`、101627 旧投影缺少 `tja_path` 键失败（新核心路径/`ese` 文件均有效）；101627 外部身份为空仅影响 handoff，不阻断内部 runtime。核心曲库日更已成功，但 ancillary 未完成。
- 旧 `score`/`catalog` 读取者 practice/Makina 尚未切到六表；旧表继续保留。
- 101627 的外部身份协议：内部 runtime 可暂时保持为空；真实 bundle/OurTaiko handoff 仍因缺外部身份不能完整导入，交接前需补真实 ID 或双方确认内部 `da2` namespace。
- `catalog_daily.maintained_fields` 旧逻辑依赖 raw-vs-merged 差异检测本地手工修正（标题/type 等）。现在 raw 由核心生成，不能再用该差异识别本地覆盖；上游日更重发同字段时可能覆盖本地修正。需要业务确认旧行为是否保持，或设计显式 override，不能假定无影响。
- 旧 raw 字段（标题/type/placeholder/数组值）收敛到核心后的外部调用方验收；`song_alias.json` 搜索数据继续保留是明确的非旧表例外。
- 每日测量/推荐域 run/partition 与 `score.partition`/`score.migration_run` 后续退出策略。
