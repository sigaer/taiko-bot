# OurTaiko 曲库与成绩 PostgreSQL 对接包

核查时间：2026-12-17。依据：运行中的 systemd 服务、生产库只读元数据，以及与生产发行包对应的 `migration/da2-postgresql` 源码。此目录没有玩家数据、凭据或资源文件。

## 可以直接发给 OurTaiko 的说明

我们目前生产使用 **PostgreSQL 16.16**，曲库和成绩的权威数据均已进入 PostgreSQL。旧运行目录里的 JSON 不再是生产读写源。接口仍可返回 JSON，数据库也保留 JSONB 元数据和原始内容作为还原证据，这与继续读写本地 JSON 文件是两回事。

曲库以 `catalog.release` 管理当前版本，`catalog.dataset` 记录数据集摘要、行数及原始字节，`catalog.item` 存放按歌曲展开的 JSONB 属性；主数据集名仍为 `song_data.json`。`catalog.song_alias` 保存旧歌曲 ID → 当前 ID 的映射。成绩采用“来源账户 → 已确认版本 → 采集快照 → 谱面汇总成绩”的结构，常用数值列已拆到 `score.chart_score_compact`；`score.document_key` 关联来源和内容摘要，`score.chart_score` 是还原来源字段后的视图。扩展字段存于 `score.field_value_compact`，由同一文档键关联。

成绩不是逐局日志：`high_score` 是采集时的最高分；皇冠次数、游玩次数、判定等按原始字段保存，不能拼成一局“完整成绩”。历史中有全量和增量快照。时间需区分上游字段、采集时间和文件元数据，不能把采集时间或 mtime 当成真实游玩时间。

建议 OurTaiko 建立独立的歌曲、谱面、来源账户、成绩快照及谱面成绩表，成绩以“歌曲 + 难度 + 单／双人侧”关联曲库。双方用户 ID、OurTaiko 曲目 ID、本地歌曲 ID和虹版 ID都需要显式区分。随包提供现状 DBML、目标参考 DBML，以及从我方 PostgreSQL 只读生成事务 SQL 的迁移工具；正式目标表名可由双方最后约定。

## 生产环境证据

| 内容 | 2026-12-17 实测 |
|---|---|
| Bot | `taiko-da2@bot.service`，发行包 `0.47.5` |
| Viewer | `taiko-da2@viewer.service`，发行包 `1.28.30` |
| PostgreSQL | `taiko-da2-pg.service`，16.16，库 `taiko_da2` |
| 当前 run | `f7871147-2b02-4316-a7df-3dd104669a0f` |
| schema_history | catalog=6；score=15（另有运行维护 DDL） |
| 曲库 | 2,996 首；93 条旧 ID 映射 |
| 来源存储状态 | managed=697；current_only=1,344。不是注册用户数，也不等于全部可读当前成绩数 |
| 已停用入口 | `taiko-bot.service`、`taiko-viewer.service`、旧 public-api / sync-receiver |

生产通过 Unix socket 连接专用 PostgreSQL。服务有 legacy guard 与路径隔离，阻止旧 userdata JSON、SQLite 和 MySQL 连接。上述统计在只读事务中获取；未导出真实玩家记录。源码中的旧 README 和旧服务名不应继续作为生产架构依据。

## 文件与表的含义

- [production.dbml](production.dbml)：生产曲库／成绩核心物理表与真实主键、唯一键、外键。是范围化现状图，不包含认证、凭据、论坛等整库表。约束的原始元数据在 [production-metadata.json](production-metadata.json)。
- [target.dbml](target.dbml)：本次设计的八张迁移目标表，由临时 PostgreSQL 中实际执行的 DDL 反向生成；不是对 OurTaiko 现有库结构的断言。
- [schema.sql](../../scripts/ourtaiko_handoff/schema.sql)：目标建表文件。
- [export.py](../../scripts/ourtaiko_handoff/export.py)：迁移入口，生成包含建表及全部 INSERT 的独立 SQL 文件。

| 生产表／视图 | 用途 |
|---|---|
| catalog.release / dataset / item | 当前曲库版本、数据集、歌曲属性；`name` 区分主曲库及其他数据集 |
| catalog.song_alias | `legacy_id → current_id`；旧成绩字节保持原样，读取时解析 |
| score.source / partition | 来源及是否 verified；`source_id` 不是 OurTaiko 登录用户 ID |
| score.head / commit_record | 原生发布的当前 head 与版本链 |
| score.observation | 某来源、版本、逻辑名称对应的文档摘要；ordinal=0 为 current |
| score.raw_record / material | PostgreSQL 内的原始内容与材料索引，用于校验／还原；不作为逐局事件 |
| score.document_key | `(run_id, partition_key, source_id, digest) → document_id` |
| score.chart_score_compact | `(document_id, ordinal)` 对应一条 upsert/remove 投影 |
| score.field_value_compact | `(document_id, path)` 对应保留类型、缺失与空值的扩展字段 |
| score.chart_score / field_value | 上述 compact 表的逻辑视图，补回 run、来源与 digest |
| score.current_seal | 已验证但只有 current 的来源，允许读取，不能冒称有完整发布历史 |
| score.history_recovery / history_snapshot / native_origin | 从旧来源恢复入 PG 的历史及其基线归属；历史 payload 保存在 PG JSON 列 |
| score.tombstone | 删除／替换证据；导出不可绕过它重新暴露旧记录 |

`score.chart_score` 的逻辑列及扩展列可参见源码 [score.py](../../da2/score.py)。缺失字段通过 field_mask 与扩展树保留，NULL 不等于 0。迁移器复用 [score_repo.py](../../da2/score_repo.py) 的当前文档选择与还原实现，不自行选择“最大 sequence”或“所有 observation”。

## 曲库键和成绩字段

| 字段 | 对接含义 |
|---|---|
| 歌曲 id | 我方当前规范 ID，不保证等于 nijiiro_id；不可用 PG 行序号替代 |
| legacy_ids | 旧 ID；迁移依据曲库规范映射，不按曲名模糊匹配 |
| ourtaiko_ids / official_id / nijiiro_id | 各自命名空间。允许一个歌曲关联多个外部资源，不能无条件做成一个唯一列 |
| level_1 … level_5 | 星级；1=简单、2=普通、3=困难、4=鬼、5=里。0／`-`／空白不是有效谱面 |
| ourtaiko_difficulties.side | single / p1 / p2，双人侧独立建谱；本次街机成绩按 single 关联 |
| max_combo 等五元素数组 | 按 course-1 取值；最大音符数、连打时间、气球等保留，不用 0 填未知 |
| shelf_status / arcade_availability | 保留原始地区、上下架和采集证据；不能当作统一的“全球可玩”布尔值 |
| bpm | 可能为范围或变化描述，保留原值，不强转一个浮点数 |
| high_score | 采集时的个人最高分 |
| good_cnt / ok_cnt / ng_cnt | 良／可／不可；并非每个上游都提供 |
| combo_cnt / pound_cnt | 连击／连打相关原字段，缺失保留 NULL |
| stage_cnt / clear_cnt / full_combo_cnt / dondaful_combo_cnt | 原始累计游玩／通关／全连／全良字段；不能作为独立游玩局累计求和 |
| best_score_rank | 原始成绩评级代码，与皇冠字段分开 |
| highscore_datetime / update_datetime / option_flg / Hiroba 扩展 | 保留在 snapshot.payload 和 chart_score.raw_row；不伪造未知时区或上游语义 |

目标规范：`batch → song → chart`；`batch → source_account → snapshot → chart_score → chart`。一次迁移独立成 batch。`source_account.ourtaiko_user_id` 必须由双方确认映射；同一用户不同地区、手动来源、合并来源保持区分。目标是交接表，接入正式 OurTaiko 账号外键需按他们现有的 ID 类型调整。

## 生成迁移文件

在本仓库根目录，用能够导入 `da2` 和 `psycopg2` 的 Python 执行（本机可用 `/opt/taiko-da2/bot-env/bin/python`）。连接通过 libpq service 配置；密码放现有受保护的 passfile，不写进命令或 Git。source service 必须能 SELECT 此文列出的 catalog / score 表与视图。若采用受 RLS 限制的角色，也须具备对应 run 和来源的读取权限；工具会设置 `taiko.run_id`，但不会授予权限。

仅导出公开曲库，无成绩读取：

```bash
python -B -m scripts.ourtaiko_handoff.export \
  --source-service sakura_handoff_readonly \
  --source-run f7871147-2b02-4316-a7df-3dd104669a0f \
  --output /private/export/ourtaiko-catalog.sql
```

导出明确映射的来源及其当前／历史成绩：

```bash
python -B -m scripts.ourtaiko_handoff.export \
  --source-service sakura_handoff_readonly \
  --source-run f7871147-2b02-4316-a7df-3dd104669a0f \
  --owners /private/export/owners.json --include-history \
  --output /private/export/ourtaiko-migration.sql
```

`owners.json` 格式（下列全是占位值）：

```json
[
  {"source_id":"SOURCE_ID", "ourtaiko_user_id":"OURTAIKO_USER_ID", "account_kind":"real", "region":"cn"}
]
```

`account_kind` 可取 real / manual / merged；region 可取 cn / overseas / unknown。不要把合并来源和成员来源当成额外独立游玩再汇总。用户映射未提供时不会扫描或导出玩家。此轮未提供双方真实用户映射，因此没有生成含真实成绩的 SQL。

导出在一个 `REPEATABLE READ READ ONLY` 事务中固定曲库、别名、当前 head 和历史；不读取旧文件，不写生产库。先完整校验，再以 0600 权限发布输出；失败不留下半个迁移文件，已有文件不覆盖。映射来源没有 verified current、当前已被删除、曲库投影不完整或别名漂移均拒绝导出。

无法关联谱面的成绩默认拒绝整个导出。若双方决定先落待处理表，可显式加 `--allow-unmapped`；记录会进入 `unresolved_score`，不会捏造歌曲／谱面或丢失原始行。工具输出各表数量用于复核。

对方确认目标后，在他们自己的目标库执行：

```bash
psql -X -v ON_ERROR_STOP=1 'service=ourtaiko_import_target' \
  -f /private/export/ourtaiko-migration.sql
```

生成文件包含建表、曲库、ID 映射、谱面、来源、快照和成绩 INSERT，整体单事务。相同文件重跑会因 batch 主键冲突而回滚，不会重复插入。重新导出生成新 batch；它是一次性迁移工具，不是增量同步或自动替换现有 batch 的任务。查询时选定一个 batch，不能跨批求和。本次没有执行任何目标生产库导入。

历史保留的是全量／增量原文及元数据；`chart_score` 为其中出现的成绩行，删除键仍在 snapshot.payload.songs_removed。不要直接用历史行做“每局成绩”，也不要将 delta 的缺行解释成删除。需要某一日完整状态时，从有效全量基线依次回放 `songs` 和 `songs_removed`；没有基线的历史保留为证据，不补造完整状态。snapshot.ordering 保留原生／恢复来源、源 ordinal 以及恢复历史 sort_time；不能按导入顺序当作历史先后。恢复历史和原生历史按逻辑名称合并，原生版本优先，删除标记优先；不按内容摘要去重观察次数。

## 已做验证与交付边界

7 项定向测试通过，其中 5 项连接独立临时 PostgreSQL 16.16，全部使用合成曲库／成绩。覆盖：旧 ID 解析、无谱面占位与双人侧、managed 与 current_only 选择、嵌套扩展和空值还原、全量／增量与恢复历史、tombstone、显式用户映射、SQL 引用转义、目标外键、重复执行回滚、待处理表、CLI 输出权限及失败不落半文件。另对生产 PG 公开曲库执行只读迁移投影核验：2,996 首歌曲、12,817 个谱面、7,606 条 ID 关联及 93 条旧 ID 映射通过校验。此核验不读取玩家成绩。未做全量真实玩家迁移或性能承诺。

源 DBML 根据只读生产元数据生成；目标 DBML 根据实际执行过的目标 DDL 生成。两份 DBML 均通过 @dbml/core 13.1.1 解析。metadata 中的 CHECK 以 Note 展示，目标 SQL 才是执行约束的权威。交付仅涉及说明和离线迁移工具，没有部署新运行代码或修改现有生产数据源。
