# DA2 旧 JSON 退出实施记录（2026-12-18）

状态：**进行中**。本记录按已确认的 Phase 0-5 顺序更新；只有完成全部阶段、测试和
回滚门禁后才修改生产发布。

用户确认（2026-12-18 12:02）：

- 连同 **31 个非歌曲数据集**一起做，不只做歌曲 JSON。
- 接受 OurTaiko 部分导入方案：**101627 外部身份保持为空**，接受真实 handoff 的
  5 个已知问题；OurTaiko target 侧允许对 101627 及其 4 张谱面 skip/allowlist。
- 4 首无 TJA 歌曲（1397、1549、1550、101622）不阻塞本目标；内部 runtime 可用内部 ID。
- 按 Phase 0-5 依次实施；授权必要的重新部署、提交、推送和测试。

旧表、旧文件和回滚 SQL 在所有阶段验收前保留，不删除。

## Phase 0 — 范围与验收（已完成）

- 旧 JSON 范围：保存于 `catalog.dataset`/`catalog.item` 的 33 个数据集（2 个歌曲、31 个
  非歌曲）和 `/home/sigaer/taiko/songs` 下 30 个旧 JSON 文件；以及仍直接读写这些旧文件
  的 3 个代码路径。
- OurTaiko 验收口径：
  - 真实 handoff 不含 101627 的可选 skip；目标覆盖 3,000/3,001 首歌、12,835/12,839 张谱面。
  - 101627 不添加外部 ID、不添加 `da2:101627` 生产映射。
  - TJA/随机增量按 2,997/3,001 首统计；4 首无 TJA 歌曲不进入 TJA/随机链路。
  - 生产 target 实际歌曲映射、owner/用户映射仍须在 Phase 4 验证。
- 旧表继续作为回滚点；本轮只读审计证据见
  [da2-old-json-audit-20261218.md](da2-old-json-audit-20261218.md) 和
  [da2-old-json-inventory-20261218.csv](da2-old-json-inventory-20261218.csv)。

## Phase 1 — 旧歌曲 JSON 退出（代码完成，待统一发布）

### 代码改动

1. `maintenance/da2/production/random_increment.py`
   - `pending()` 的歌曲/谱面输入改为 `da2_slim.chart` + `da2_slim.song`；
     `song_data.json` 与 `catalog.v2_chart` 不再提供歌曲 TJA/标题/谱面音符数。
   - 只对真正待模拟的歌曲查询谱面，构建模拟器需要的 `tja_path`、`max_combo`、
     `level_1..5`；不再查询全量 `song_data_item`，避免 worker 的语句超时。
   - `resource_source` 为空时按 `ese`；引擎仍为固定模型
     `/opt/taiko-da2/random-model`，输入显式传入资源根。
   - V2 baseline 常数（8 列）暂由旧 `catalog.v2_chart` 提供，留待 Phase 2 B1 迁移
     `constants_id_v2` 后移除。**这是 Phase 1 的已知临时旧 JSON 依赖。**
2. `da2/catalog_auxiliary.py`
   - `images`/`audio`/`scores`/`rating`/`song-mirror` 的歌曲输入改为
     `da2_slim.slim_catalog.catalogue_rows()`；不再读取旧 `song_data.json`。
   - V1/score/branch 等非歌曲输入仍走旧投影，属于 Phase 2。
3. `maintenance/da2/production/makina/catalog.py`
   - Makina `song_data.json` 改为实时由 `da2_slim` 构造（含 1548/101627），并保持
     socket 的元数据/字节接口；`song_alias.json`、`song_id2tjapath.json` 仍走旧投影，
     属于 Phase 2。

### 验证

- `py_compile`：上述三个文件通过。
- 生产只读验证：
  - 新核心 V2 谱面集合 6,155 与旧 `catalog.v2_chart` 逐键一致，`notes` 0 差异；
  - 待模拟集合仍为 4 张：1548 hard/oni、101627 hard/oni；
  - 新核心 1548/101627 的 `tja_path`、TJA 资源文件都在 `ese` 下有效；
  - 生产 worker 身份执行新 `pending()` 返回 4 行；固定模拟引擎
    `/opt/taiko-da2/random-model/random_increment.py --compute` 对该 4 行输出 4 行、
    stderr 为空；
  - 新 `catalog_auxiliary.project('images'/'rating')` 读新核心 3,001 首歌，1548 存在；
  - 新 Makina snapshot 返回 3 个文件，`song_data.json` 含 3,001 首、1548/101627 均在。
- 生产未发布、未写 `random_v2_increment`；旧表和旧文件未动。

### Phase 1 尚未关闭的事项

- 统一发布/部署放到 Phase 5；届时需按 0.48.3 构建 Bot 制品、更新发布清单并跑生产日更。
- `random_increment` 仍需要旧 V2 baseline 常数（Phase 2 B1）。
- 旧文件代码路径（Bot `tset`、Viewer 年度总结、practice）留待 Phase 3。
- 旧 `song_data.json`/`song_data_raw.json` 行仍在旧表作为回滚，不在 Phase 1 删除。

## Phase 2 — 31 个非歌曲数据集（待实施）

### B1a — V2 constants（代码完成，待统一发布）

- 新增 `da2/catalog_store.py`：新 schema `da2_catalog`，首批表
  `da2_catalog.chart_constant(chart_id, sub_constant_1, main_constant, sub_constant_2,
  stamina, handspeed, burst, complex, rhythm)`；提供安装、旧 V2 回填和每日写入。
- `da2/slim/catalog.upsert` 现在同时写入新 `chart_constant`；`_constants_csv` 解析全部
  8 个 V2 常数。新日更后续发布会写新表，旧 `constants_id_v2` 暂时保留供回滚和
  B1b 评分链路使用。
- `random_increment.py` 的 V2 baseline 改为 `da2_catalog.chart_constant`；
  `da2.catalog.v2_snapshot` 改为 `da2_slim.chart` + `da2_catalog.chart_constant`；
  Viewer `constants.ts`/`random-v2.ts` 改为新表（random_v2 模型状态仍暂留旧表）。
- QA 验证：新 schema/表安装与回填 6,151 行（QA 数据版本；生产为 6,155）；新
  `_constants_csv` 解析 6,151；事务内全量 `write_chart_constants` 6,151 行；新
  `v2_snapshot` 在 QA 可加载；Viewer TS 语法检查通过；新表角色 SELECT/INSERT 权限通过。
- 生产尚未安装新 schema/表，也尚未发布；生产发布需先执行新 schema 安装与回填。
- 仍待 B1b：旧 `constants_id_v2`/`catalog.v2_chart` 的日更计算、评分/rating 读取、
  `catalog_daily` 和 admin 发布函数；`random_v2`/`random_v2_increment` 状态与
  `catalog.ourtaiko_input` 仍属后续 B1 决策。

### B1b — rating 与旧 V1/V2 活跃读取（代码完成，待统一发布）

- 新增 `da2_catalog.rating_const`、`da2_catalog.rating_song`（21 个评分字段的 typed 表）及
  `rating_item`/`rating_document` 兼容视图；`da2_catalog.install` 一并创建并授权。
  `write_rating` 校验并全量替换评分快照；`rating_document` 重建旧消费者需要的同一 JSON 形状。
- Bot `da2/catalog.py` 对 rating/V2 的 `stamp`/`_read` 改为新核心；`public_catalog_cache` 等
  内部调用者自动切换。
- 新日更 `da2/catalog_daily` 的 `read_catalog` 改从新核心读取 rating/V2；rating 计算完成后
  写入新 rating 表；V2 写入新 `chart_constant`。`catalog_auxiliary` 的 rating/V1 读取也切到
  新评分文档。
- Viewer `catalog.ts` 的 rating dataset、歌曲评分条目、const table，以及
  `publication-catalog.ts` 的评分公开数据集，全部改读新表/新视图；原公开 URL 保持不变。
- QA 验证：从旧数据回填 1,523 评分行、63 个 V2 常数；新 `rating_document` 与旧评分 JSON
  **完全相等**；新日更 `read_catalog` 可读取新 rating/V2 以及其余旧数据集；Bot 新
  `stamp`/`_read` 可读 rating 与 V2；Viewer TS 语法检查通过；新表/视图权限通过。
- **尚未切换/保留项**：旧 `catalog.dataset` 的 rating/V2 仍被旧 `catalog.publish_daily_slim`
  和 `admin_catalog.sql` 在回滚/管理路径写入；`refresh_growth_model_slim`、admin publish、
  旧日更 SQL 和离线工具仍读取旧 V1/V2；这些属于 B1b 的剩余写入/辅助路径，不能宣称旧
  V1/V2 已彻底清退。`random_v2`/`random_v2_increment` 状态仍留待 B1c。

### B1c — random_v2 状态与 OurTaiko 输入（代码完成，待统一发布）

- `da2_catalog.install` 新增 `random_v2`、`random_v2_increment`、`ourtaiko_input` 新表。
- `catalog_store.migrate_random_state` 从旧状态复制当前 run 的 manifest/summary/skipped、
  19 条随机增量及 OurTaiko 输入；`save_random_chart` 按新 `chart_constant` 校验并写入新增量表。
- `random_increment.pending/save` 全面改读/写新表；旧 `catalog.save_random_chart` 仅留回滚。
- `da2/ourtaiko.py` 与日更 `catalog_refresh.py` 改读写新 `ourtaiko_input`。
- Viewer `random-v2.ts` 改读新 random_v2/increment。
- QA 验证：安装并回填 1 条 random_v2、19 条 increment、10 条 OurTaiko 输入（QA 数据版本）；
  新表角色权限通过；`save_random_chart` 校验写入成功；`ourtaiko.stage` 写入/读取新表成功；
  TS 语法检查通过。生产尚未安装/回填，统一在 Phase 5 前处理。

### B2/B3 — 共享核心数据集（部分完成，待收尾）

- 新 `da2_catalog.shared_dataset`/`shared_item` 承载剩余 29 个共享数据集（称号、搜索、别名、
  位置、成绩线、goku、地图、道场、twso、README 等）；`migrate_shared` 已从旧数据集回填。
- Bot `da2/catalog.py` 对所有剩余共享数据集的 `stamp`/`_read` 改读新 store；`catalog_daily`
  与 `catalog_auxiliary` 改从新 store 读取。
- Viewer `catalogDataset`、公开数据集 manifest、数据下载、标题/分支数据与 arcade snapshot
  全部改读新 store；管理端 song_alias 写入会同步新 store。
- 官方称号刷新改读/写新 store；旧发布后将结果镜像到新 store。
- 新日更在旧发布后把变更的 29 个共享数据集镜像到新 store（旧表继续作为回滚点）。
- QA：29 个共享数据集、14,465 行全部回填；Bot 对标题/别名/位置/成绩线/arcade/README/
  ourtaiko 等新读取正常；新日更读取 13 个当前文档成功；辅助 rating 投影读取新 song_score
  成功；权限通过；TS/Python 语法检查通过。
- **新增切换**：`catalog.refresh_growth_model_slim` 改为读取新评分文档和新共享
  `song_alias`，日更/称号发布在共享 make mirror 后重新刷新增长模型；admin 的
  `admin_desired_charts` 的 V2 常量子查询改读新 `chart_constant`；Bot arcade cache 改读/写
  新 shared store；`da2_admin_app` 获得新 catalog 只读权限。这些 SQL 已在 QA 应用并验证。
- **未完成**：旧 `catalog.publish_daily_slim` 仍是主写入（新 store 为镜像），旧共享表仍被旧
  SQL 写入；admin publish 的 release revision、`da2/models.register_growth`、`catalog.seed`、
  `makina/seed.py`、称号/别名旧发布和 `bot_parity` 的旧 alias 函数仍读旧表。B2/B3 不能宣称
  全部清退；旧发布写入作为回滚点保留，Phase 5 前需收敛。
- 生产新 schema 尚未安装和发布，旧表继续保留。

## Phase 3 — 旧文件路径（tset 已完成，annual/practice 待实施）

- Bot `tset` 的 center/client 两个实现均改走新的 DB 别名服务：
  - 读 `da2_catalog.shared_dataset`（song_alias.json）；写新共享 store 并重建 song_alias item；
  - 不再读写 `songs/song_alias.json`，不再调用旧 `catalog.bot_add_alias`；
  - 别名操作日志写入新 `da2_catalog.alias_action` 表；
  - 原 `logs/alias_action_log.json` 不再写入。
- QA：别名服务新增/重复检测通过，新共享 store 可读回，日志写入成功；未触碰生产。
- Viewer 年度总结改为从新核心读取 `da2_slim.song_data_item` 和新 rating 文档，生成到年度缓存目录后再交给生成器，不再读取 `repoRoot/songs/*.json`；生成器仍使用用户 userdata 文件（用户数据，不是旧 catalog JSON）。
- practice 在启动时从新核心生成 `TAIKO_CENTER_ROOT/songs/song_data.json`，NativeReader 的用户数据仍来自用户 userdata 文件；旧 `songs/*.json` 不再作为输入。
- 离线工具维持归档用途。

## Phase 4 — OurTaiko 部分导入（target 导入 CLI 完成，生产待执行）

- `scripts/ourtaiko_handoff/import_bundle.py` 新增 `--skip-source-song`（可重复）：
  在映射校验前显式剔除指定的 source song，并联动剔除其谱面、谱面成绩、外部 ID；
  最终报告记录 `skipped_source` 计数。
- 真实 handoff 用 `--skip-source-song 101627` 在 QA target 执行成功：
  - 应用 3,000 首歌、12,835 张谱面、4,618 个外部 ID、4 sources、318 scores、4 owners；
  - 跳过 1 首歌、4 张谱面（101627 / chart 25671–25674），0 个外部 ID、0 条成绩；
  - QA target 10101627（101627）在导入后无任何外部 ID，`da2:101627` 未恢复；
  - QA target 保留 3,001 首歌、12,839 张谱面。
- 未添加 `da2:101627` 生产映射；101627 外部身份仍为空。
- 生产 target 的 3,000 首映射与 owner/用户映射仍须在 Phase 5 实际执行后验证。
- 导出工具仍导出完整 3,001 首；当前由 target 在导入时显式 skip 实现部分导入。

## Phase 5 — 发布、回归与清理（生产已部署，清理待全部验收）

- 已完成生产部署：Bot 0.48.3 / Viewer 1.28.32，新 `da2_catalog` 安装与回填，SQL 函数更新，
  日更成功（随机 4 张、release/growth 更新），Viewer/公共 API/单曲 V2/公共数据集 smoke 通过。
  完整执行与回滚信息见 [da2-json-exit-production-20261218.md](da2-json-exit-production-20261218.md)。
- 部署中修复：V2 常量回填参数绑定、Viewer numeric/单曲 bigint 类型、Bot V2 numeric 推荐类型、
  growth 刷新函数 worker 权限。
- 旧 `catalog` 表、旧发布写入、旧文件与旧制品仍保留；尚未达到全部验收，不清理旧
  `catalog.dataset`/`catalog.item` 或旧文件。Production OurTaiko target 不在本机，需由
  OurTaiko target 侧执行并验证 3,000 首导入/owner 映射。
