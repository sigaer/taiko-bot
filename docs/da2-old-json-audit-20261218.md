# DA2 旧 JSON 依赖与 OurTaiko 覆盖审计（2026-12-18）

**状态：只读审计与统计。本轮没有修改生产代码、生产库、Bot/Viewer 运行配置或日更逻辑，也没有执行迁移。**

统计时点：2026-12-18 10:40–11:00 CST。生产 run：
`f7871147-2b02-4316-a7df-3dd104669a0f`。生产 Bot `0.48.2`，Viewer `1.28.31`。

审计范围：`taiko-da2` 的生产服务（Bot/worker/timer/sync、Viewer、public API、titles、daily
catalog、Makina、practice、read/compute/dashboard/account 等）及其当前源码、生产
`catalog.dataset/item`、主机旧文件 `/home/sigaer/taiko/songs`、OurTaiko handoff 的 QA
最终导出/拒绝报告。**不含**对每个 Viewer 页面的实际点击测试；也不把新六表内部的 JSONB
`extra` 列算作“旧 JSON”。

完整逐项清单见 [da2-old-json-inventory-20261218.csv](da2-old-json-inventory-20261218.csv)。

## 1. 结论摘要

1. **旧 JSON 仍有两层，而且都在生产半径内。**
   - 旧数据库投影 `catalog.dataset`/`catalog.item` 仍有 **33 个数据集、48 MiB、28,147 行**；
     其中 **2 个歌曲数据集**（`song_data.json`、`song_data_raw.json`）和 **31 个非歌曲数据集**。
     新六表只承接了歌曲/谱面；这 31 个非歌曲数据集仍被 Bot、Viewer、public API、titles、
     日更 ancillary、Makina 等读取或写入。**不能把“歌曲六表已切换”理解为“旧 JSON 已退出”。**
   - 主机还有 **30 个旧 JSON 文件、60.9 MiB**（`/home/sigaer/taiko/songs`，目录总计
     229 MiB，最后修改集中在 12 月 14 日）。这些文件在 Bot/worker/public 服务里被
     `ProtectHome=yes`/`PrivateTmp=yes` 和 `/tmp/da2` 隔离，主要只剩离线维护工具；
     但仍有少量**现存代码路径直接读/写文件**（见 §3；Bot `tset` 是否仍被当前进程加载
     本轮未触发验证）。
2. **当前日更的 1548/101627 失败只是旧歌曲 JSON 依赖的一个出口。** `random_increment` 读旧
   `catalog.item` 的 `song_data.json`，所以 1548 空 `tja_path` 解析成 charts 目录、101627
   缺 `tja_path` 键；新核心 `da2_slim` 对两首歌都有有效 TJA 路径和 `ese` 资源文件。只把
   `random_increment` 改到新核心，后面 `catalog_ancillary`（images/audio/scores/rating/mirrors）
   仍会读旧 `song_data`/旧 rating/旧 V1/V2 等非歌曲 JSON；完整“去旧 JSON”要把这些消费者
   一并列出，而不是只修 1548/101627 两首歌。
3. **OurTaiko 覆盖率足够支撑“大部分曲目正常”的阶段性目标。**
   - 歌曲 3,001、谱面 12,839、外部 ID 4,618（legacy 93、nijiiro 1,462、official 66、
     ourtaiko 2,997）。
   - 有任意外部 ID 的歌曲 **3,000/3,001（99.97%）**；无外部 ID 的只有 **101627（KAИNABI）**，
     对应 4 张谱面。QA 真实 handoff 导出为 3,001 歌/12,839 谱/4,618 ID/4 sources/318
     scores/4 owners；真实导入因 101627 被整笔拒绝，问题恰为 **5 个**：
     `song 101627 no_external_identity` + 4 个 `chart unmatched_target_song`。测试 bundle 加入
     `da2:101627` 后可成功导入；生产没有偷偷添加该映射。
   - 有 OurTaiko 身份（`namespace=ourtaiko`）的歌曲 2,997；TJA 路径非空 2,997；
     最新 `catalog.ourtaiko_input` 有 2,997 张 OurTaiko 谱面。4 首歌没有 TJA 路径
     （1397、1549、1550、101622），4 首歌没有 OurTaiko 身份（101620、101621、101622、
     101627）。
   - 因此“大部分曲目正常”的建议验收口径是：**接受 101627 及其 4 张谱面暂不进入
     OurTaiko handoff；其余 3,000 首歌/12,835 张谱面为目标覆盖（均 99.97%）**；
     TJA/随机增量类功能按 2,997/3,001（99.87%）统计。**目标库实际映射和生产 owner
     用户映射仍是独立待确认项，不能由歌曲覆盖率替代。**
4. **推荐预计算在 0.48.2 后恢复，不代表推荐输入已脱离旧 JSON。** 生产 `PrecomputeQueue`
   不再报 fingerprint 冲突，但推荐/评分仍依赖旧 `rating_structured_with_ids.json`、
   `constants_id_v2.csv`、`v2_chart`/`random_v2` 等。旧表/旧数据集未删除，rollback 边界
   仍按生产记录保留。

## 2. 生产功能审计（按数据源）

| 功能/入口 | 当前主数据源 | 仍依赖的旧 JSON/旧投影 |
|---|---|---|
| 公共 `/api/song_data` | `da2_slim.song_data_item` | 旧 `song_alias.json`（附加 aliases） |
| Viewer 歌曲列表/详情、首页 | `da2_slim.song` | 旧 `rating_structured_with_ids.json`、`song_alias.json` |
| Viewer `/api/taiko/data/*`、开发者 API | `da2_slim` 歌曲；旧数据集投影 | `song_alias`、rating、region_map、music_donda、song_difficulty、song_score、taiko_goku、grade_dojo、analyze、tja_note_counts、city、twso、branch_audio 等 |
| Viewer V2 constants / 计算器 | 新分数；旧 V2 | `constants_id_v2`、旧 `catalog.v2_chart` |
| Viewer random V2 | 新分数；旧模拟状态 | `constants_id_v2`、旧 `v2_chart`、`catalog.random_v2`/`random_v2_increment` |
| Viewer 后台歌曲/别名/评分管理 | 歌曲数据走新核心；评分/别名走旧投影 | `song_alias`、rating；别名写入仍走旧 `catalog.dataset/item` |
| Viewer 账号年度总结 | 账号走新 PG；年度产物读旧文件 | `songs/song_data.json`、rating、userdata 文件；生产 `getRuntimePaths()` 返回 `/nonexistent/da2` |
| Bot 控制路由/歌曲搜索 | 歌曲标题走目录；路由索引读旧别名 | `song_alias.json` |
| Bot 评分/B30/趋势/分数线 | 当前成绩走新核心 | rating、constants、`v2_chart`、scoreline/goku |
| Bot 推荐/Portfolio | 成绩走新核心；输入材料仍读旧投影 | V2 constants、rating、title、scoreline 等 |
| Bot 歌曲位置 | 新分数；旧位置索引 | `cn_song_positions.json` |
| Bot 称号/自定义称号 | 新 PG 账号；目录仍读旧称号数据 | `title_catalog_cache.json` |
| Bot `tset` 别名命令 | 旧文件 | 相对路径 `songs/song_alias.json`、`logs/alias_action_log.json` |
| Bot 公共标题 API | 旧称号目录 | `title_catalog_cache.json` |
| titles 服务 | 旧称号数据集 | `title_catalog_cache.json`（经旧发布函数写 `catalog.dataset/item`） |
| 日更 catalog_refresh | 新核心歌曲/谱面；非歌曲仍旧 | rating、constants、title*、ourtaiko_charts、song_id2tjapath、taiko_song_database、cn_song_positions、analyze、catalog_constants |
| 日更 random_increment | 旧 JSON | 旧 `song_data.json`、`catalog.v2_chart`、`ourtaiko_charts`、random_v2 状态 |
| 日更 ancillary（images/audio/scores/rating/mirrors） | 旧 JSON | 旧 `song_data.json`、rating、score、branch、taiko_goku 等 |
| Makina adapter | 旧 JSON | `song_data.json`、`song_alias.json`、`song_id2tjapath.json` |
| practice | 旧 `score.business_head`/`current_seal` | 旧 `root/songs`、`root/userdata` 文件（当前 `practice 13 unconfirmed`，未走到确认后的文件读取） |
| 当前成绩/历史/公共成绩 API | `da2_slim` | 无旧歌曲 JSON |
| OurTaiko 导出/接收 | `da2_slim` + `catalog.ourtaiko_input` | 导出无；旧 `ourtaiko_charts` 仍供旧日更/Makina 使用 |
| 备份/存储维护 | PG | 无旧 JSON |

补充：非 JSON 但同属旧模型的生产依赖还有 practice 读旧 `score.business_head`/
`current_seal`、dashboard 读旧 score 表、旧 `score.*` 回滚表。这些不在“旧 JSON”清单内，
但不应在退出旧数据结构时遗漏。

## 3. 旧 JSON 依赖清单

### 3.1 旧数据库 JSON 投影（33 个）

- 总数 33：2 个歌曲数据集、31 个非歌曲数据集；48 MiB、28,147 行。
- 高影响、当前活跃的旧投影：
  - **歌曲**：`song_data.json`（random_increment、Makina、日更 images/audio/scores/rating、
    旧离线）；对 1548/101627 已过期，不能作为新日更输入。
  - **评分/V2**：`rating_structured_with_ids.json`、`constants_id_v2.csv`；Viewer/Bot/
    public API/日更评分均仍有读取。
  - **搜索/别名/称号**：`song_alias.json`、`title_catalog_cache.json`、
    `title_song_relations.json`、`title_wikitable*.json`；Viewer 搜索/管理、Bot 路由/search、
    titles 服务、Web/API 均仍有读取。
  - **位置/谱面辅助**：`cn_song_positions.json`、`ourtaiko_charts.json`、
    `song_id2tjapath.json`、`taiko_song_database.json`、`song_score.json`、
    `taiko_goku_onis.json`、`taiko_goku_all_levels_stream.json`、
    `analyze_result_filtered.json`、`branch_audio_manifest.json`、`tja_note_counts.json`。
  - **共享/公开数据集**：`music_donda_list.json`、`song_difficulty.json`、`region_map.json`、
    `city.json`、`arcade_map-v1`、`grade_dojo_nijiiro_2025_simple.json`、
    `grade_dojo_nijiiro_2026_simple.json`、`grade_dojo_nijiiro_history_simple.json`、
    `progress-options-v1`、`catalog_constants.json`、`twso_data.json`、`twso_cn_data.json`。
  - **旧/回滚**：`song_data_raw.json`、`_index.json`、`README.md`。
- 完整的 33 行（大小、行数、状态、当前读者/用途）见 inventory CSV 的 `db_dataset` 行。
- 该文件/数据集仍由旧 `catalog.dataset`/`catalog.item` 提供服务；新六表没有承接这些非歌曲
  数据集。字段级退出前提和原消费者清单仍见
  [da2-slim-field-disposition.csv](da2-slim-field-disposition.csv)。

### 3.2 旧文件 JSON（30 个）与仍直接读/写文件的代码

- `/home/sigaer/taiko/songs`：30 个 `.json`，60.9 MiB；目录总计 229 MiB（含非 JSON 资源）；
  JSON 最后修改集中在 12 月 14 日。生产服务根路径 `/tmp/da2`、`/tmp/daily`、
  `/nonexistent/da2` 当前均不存在；Bot/worker/public 使用 `ProtectHome=yes`/`PrivateTmp=yes`。
- 因此：**旧文件主要是归档/离线维护输入，不再是 Bot/Viewer 主服务的正常读取路径**；
  但旧 JSON 的**数据库投影**仍是活跃依赖（§3.1）。不要把旧文件的“未挂载”误判为“无旧 JSON
  依赖”。
- 仍存在的**直接文件代码路径**：
  1. **Bot 别名管理** `taiko_bot/runtime/player/client/management_cluster.py`：`tset` 命令模块
     直接 `open("songs/song_alias.json")`，还写 `logs/alias_action_log.json`。它没有走
     `catalog`/`da2_slim`；在生产容器根 `/tmp` 下，`songs/song_alias.json` 不存在。即使
     该命令被触发，也不会更新 PG/Viewer 搜索别名。该模块/命令是否仍被当前 Bot 进程加载、
     以及是否仍有用户使用，本轮未做运行时触发验证。
  2. **Viewer 年度总结** `server/services/account/annual-summary/runtime.ts` 及 worker：
     解析 `repoRoot/songs/song_data.json`、`rating_structured_with_ids.json`、userdata。
     生产 `getRuntimePaths()` 在 `TAIKO_DA2_MODE` 下返回 `/nonexistent/da2`，所以代码路径
     仍依赖旧文件，但在当前生产根下不可用。
  3. **practice** `maintenance/da2/production/practice.py`：`NativeReader` 使用
     `TAIKO_CENTER_ROOT/userdata` 与 `songs`；生产根 `/tmp/da2`。当前日志为
     `practice 13 {'unconfirmed': 13}`，未执行确认后的文件读取，但依赖仍存在。
  4. **离线/维护工具**：`taiko_bot/offline/*`（如 `ourtaiko_catalog.refresh_catalog`、
     `catalog_import`、`catalog_repair`、`song_update_task` 的旧文件选择路径等）、
     `maintenance/da2/final_*` 等继续直接读/写旧文件；它们不是当前 Bot/Viewer 常驻服务。
     `ourtaiko_catalog.refresh_catalog()` 在 `run_id` 存在时明确拒绝，不能作为新日更路径。
- 30 个文件逐项见 inventory CSV 的 `file_json` 行；活跃直接文件代码路径的旧文件为
  `song_alias.json`、`song_data.json`、`rating_structured_with_ids.json`（以及 practice 的
  userdata/songs，不属于 `songs/*.json` 清单）。

### 3.3 不在本次“旧 JSON”范围、但需要区分的 JSON

- 新六表自身的 JSONB 对象列（`da2_slim.song.extra`、`chart.extra`、`chart_score.extra`、
  `score_source.extra`）是新的关系模型内部字段，不是旧 `catalog.item/dataset` 投影，也没有在
  本次 33/30 统计中重复计算。如果要求“完全不用 JSON”包括这些列，需要另立 schema 任务。
- 旧 `score` 表、portfolio 旧表、practice 旧 `business_head`/`current_seal` 属于旧表依赖，
  不是旧 JSON；其中 practice/dashboard 仍为旧读取者。
- 生产 `taiko-da2-catalog.service` 仍 failed（random_increment 旧投影，§1）；其余核心服务
  状态为 active。上午 09:43 的 `account@`、10:03 的 `read@`、历史 `compute@`/`dashboard@`
  透明失败单元属于 per-request transient，日志没有显示旧 JSON 调用，未纳入本清单；如要
  宣称“所有功能可用”，还需单独追这些失败。

## 4. OurTaiko 覆盖统计（建议作为“大部分曲目正常”的验收基础）

### 4.1 当前新核心数据

| 指标 | 数值 |
|---|---:|
| 歌曲 | 3,001 |
| 谱面 | 12,839 |
| 外部 ID 总数 | 4,618 |
| ├ legacy | 93（92 首歌） |
| ├ nijiiro | 1,462 |
| ├ official | 66 |
| └ ourtaiko | 2,997 |
| 有任意外部 ID 的歌曲 | 3,000 / 3,001（99.97%） |
| 无任何外部 ID 的歌曲 | 1（101627） |
| 无任何外部 ID 的谱面 | 4（101627 的 4 张） |
| 有 OurTaiko 身份的歌曲 | 2,997 |
| 无 OurTaiko 身份的歌曲 | 4（101620、101621、101622、101627） |
| 有 TJA 路径的歌曲 | 2,997 |
| 无 TJA 路径的歌曲 | 4（1397、1549、1550、101622） |
| 最新 `catalog.ourtaiko_input` | 11 次导入，最新 2,997 张谱面 |
| 带 `ourtaiko` 谱面扩展的谱面 | 6,596 |
| 有 `notes` 的谱面 | 12,083（756 张为空） |
| 有 rating const 的谱面 | 6,155 |

### 4.2 QA 真实 handoff 与拒绝结果

QA 最终导出 `handoff-export-final/manifest.json`（非生产写入）：

- `song=3001`、`chart=12839`、`song_external_id=4618`、`score_source=4`、`chart_score=318`、
  `owners=4`；`catalog_only=false`、`errors=0`；4 个 source 为 manual 1 / merged 1 / real 2，
  region 为 cn 1 / overseas 1 / unknown 2。
- 真实 target 导入 `handoff-reject-final.json`：`status=rejected`、`issue_count=5`，问题全部
  来自 101627：`song 101627 no_external_identity`，以及其 4 张谱面（chart 25671–25674）
  `unmatched_target_song`。目标未写入。
- 测试 bundle 增加 `da2:101627` 并在 target 预置映射后可完整导入；**本审计建议按用户
  要求保持 101627 外部身份为空，不采用该内部 namespace 作为生产方案，接受真实 handoff
  的 5 个已知问题**。
- 生产 target 的实际映射和生产 owner 用户映射尚未用真实 target 完整验证；QA 里的
  4 sources/318 scores/4 owners 是 QA 矩阵的一部分，不能替代生产 target/owner 验收。

### 4.3 两首边界歌曲

- **101627 KAИNABI**（2026-12-17，南梦宫原创，non_arcade，`shelf_status=2`）：无任何外部
  ID；新核心 TJA 为 `09 Namco Original/KAИNABI/KAИNABI.tja`，文件存在（7,125 B）；4 张谱面。
  它是唯一造成 OurTaiko 真实 handoff 5 个拒绝项的歌曲。旧 `song_data.json` 缺 `tja_path`
  键，导致旧 random_increment 的 `KeyError`；这是旧 JSON 问题，不是“外部身份为空”导致。
- **1548 よ～い！スターと！トビダスクール**（Yoi Start Tobidaschool，2026-12-16）：有
  OurTaiko ID；新核心 TJA 与 `ese` 文件存在；旧 `song_data.json` 的 `tja_path` 为空，
  旧 random_increment 解析到 charts 目录而 `IsADirectoryError`。它不阻塞 OurTaiko handoff。
- 这两首的新核心 TJA 都有效；旧日更失败来自旧 JSON 投影，不是新核心缺失 TJA。

### 4.4 建议的“大部分曲目正常”口径

- **OurTaiko handoff**：允许 101627 及其 4 张谱面暂不进入；目标覆盖
  3,000/3,001 首歌、12,835/12,839 张谱面（均 99.97%）。目标库仍需对 3,000 首歌完成
  `song_external_id` 映射；101627 不补映射、不使用内部 `da2` namespace。
  **注意：当前 `import_bundle.py` 是整包校验，101627 的 5 个 issue 会使整笔拒绝并
  写入 0 行。若保持 101627 映射为空又要导入其余 3,000 首，OurTaiko target 侧必须先
  支持显式 skip/allowlist（或 partial 导入）；否则“3,000 首覆盖”不会自动变成导入结果。**
- **TJA/随机增量/需要 TJA 的功能**：按 2,997/3,001（99.87%）统计；4 首无 TJA 的歌曲
  单独列为已知边界；不要求它们进入本次随机谱面链路。
- **用户/成绩 handoff**：4 sources/318 scores/4 owners 是 QA 样本；生产 target 的实际
  owner 映射和用户映射需要单独确认，不能把“歌曲覆盖 99.97%”当作“用户/成绩已验收”。
- 这一口径需要用户确认；在确认前不修改生产。

## 5. 执行方案（提案，本阶段不实施）

### 5.1 先明确“不依赖 JSON”的范围

建议分两层，避免把 31 个非歌曲数据集和 4 个旧文件特性混成一次大迁移：

- **范围 A（先做，解决日更与旧歌曲投影）**：旧 `song_data.json`/`song_data_raw.json` 的
  所有活跃读取者，以及依赖它们的日更 ancillary/Makina；不涉及 31 个非歌曲数据集。
- **范围 B（再做，完整去旧 JSON）**：31 个非歌曲数据集在 Bot/Viewer/public/titles/日更/
  Makina 等消费者中的读取，以及 3 个旧文件代码路径。范围 B 是独立的大改，不能和范围 A
  混为一个提交。

### 5.2 分阶段

**Phase 0 — 范围与验收确认（不写代码）**

- 确认 101627 保持空外部身份、接受真实 handoff 5 个问题；确认 4 首无 TJA 歌曲不进入
  TJA/随机链路，或给出业务例外。
- 确认 target 实际映射、生产 owner/用户映射由谁提供；确认范围 A/B 的执行顺序。
- 从现有 `da2-slim-field-disposition.csv` 固化每一数据集的单一目标，不再增加双写/双读。

**Phase 1 — 范围 A：旧歌曲 JSON 退出**

1. `random_increment`：
   - 输入改为 `da2_slim.song`/`chart` 和新核心 TJA 路径；`resource_source` 空值按 `ese`；
     使用内部 song ID，不要求外部身份映射。
   - 核对新 `chart.notes`/旧 `total_notes`、difficulty、TJA 解析的一致性；不能把旧
     `v2_chart` 的 `total_notes` 直接当新字段。
   - `catalog.random_v2`/`random_v2_increment` 状态是否保留为旧的 JSON 模拟状态要先决定；
     若保留，只作为随机模型状态，不能再把旧 song_data/v2_chart 当输入。
2. 日更 ancillary：把 `catalog_auxiliary` 的 images/audio/scores/rating/mirrors 中的旧
   `song_data` 读取换成新核心；明确其仍读取的旧非歌曲数据集（范围 B，不能假装已解决）。
3. Makina：把 adapter 的 `song_data` 读取切到新核心；`song_alias`/`song_id2tjapath`
   仍属范围 B，需在 step 2/3 的依赖中标注，不作为“已完成去 JSON”。
4. 将旧 `song_data`/`song_data_raw` 从活跃读取中移除；旧行保留回滚，不提前删除。

验证：daily `--pending`、4 张 1548/101627 谱面计算、一次完整 `taiko-da2-catalog.service`、
公共/API/Viewer、Makina 抽查；不得修改 101627 外部身份；不得以旧数据覆盖新歌曲 1548/101627。

**Phase 2 — 范围 B：31 个非歌曲旧 JSON 数据集**

按消费者和风险拆批：

1. **B1 评分/常量/推荐输入**：rating、constants/V2、`v2_chart`、random_v2 状态；覆盖
   Viewer 评分/计算器、Bot 评分/趋势/B30/推荐、public API、日更 rating。
2. **B2 标题/搜索/别名/位置**：`title_catalog_cache`、`title_song_relations`、
   `title_wikitable*`、`song_alias`、`cn_song_positions`；覆盖 titles 服务、Viewer 搜索/
   管理、Bot 路由/位置、public 标题 API。
3. **B3 其余共享数据集**：scoreline/goku、branch/audio、analyze/tja_note_counts、
   maps/city/region/difficulty/music_donda/arcade_map、grade_dojo、progress-options、
   catalog_constants、twso、_index/README。
4. 对每个数据集先确定新 PG 目标（扩展 `da2_slim` 或独立域表）和唯一的发布/消费路径；
   旧表只作回滚，不做长期双读。仅“改客户端的 SQL”不足以替代这些数据集的存储。
5. 旧 `song_data_raw`、旧非歌曲 `catalog.dataset`/`catalog.item` 在全部消费者验收后退出；
   在此之前不能删除旧表或旧数据集。

**Phase 3 — 旧文件代码路径**

- Bot `tset` 别名：用 PG 别名数据/管理 API 替代直接文件读写，并在别名数据集迁移后统一。
- Viewer 年度总结：改为新核心/新 PG，或明确下线；不能依赖 `/nonexistent/da2` 下的旧文件。
- practice：把 `userdata`/`songs` 文件依赖改为新核心读取；旧 `score.business_head`/
  `current_seal` 也需列入旧表退出计划，不与 JSON 混为一谈。
- 离线/维护工具：保留只读归档；在范围 B 完成后逐步移除对 `/home/sigaer/taiko/songs` 的
  写路径。

**Phase 4 — OurTaiko 目标侧**

- 保持 101627 外部身份为空，不添加内部 `da2` namespace；接受真实 handoff 的 5 个已知
  问题；同时要求 OurTaiko target 侧支持对 101627 及其 4 张谱面的显式跳过/allowlist，
  否则真实导入仍会整笔拒绝，不能得到 3,000 首的目标结果。
- 验证 target 对 3,000 首歌的 `song_external_id` 映射；确认生产 owner/user 映射；
  以 3,000/3,001 歌、12,835/12,839 谱为覆盖率验收值。
- 101627 的 4 张谱面、4 首无 TJA 歌曲、4 首无 OurTaiko 身份歌曲作为显式例外清单记录，
  不用“全量成功”描述。

**Phase 5 — 清理与回滚**

- 只有在范围 A/B 全部消费者验收、target/owner 验证、旧表回滚窗口结束后，才删除旧
  `catalog.dataset/item`、旧 JSON 文件和旧表；当前仍保留。

### 5.3 需要用户确认的事项

1. “不要依赖 JSON”是否指 **范围 B（31 个非歌曲数据集 + 旧文件）全部**，还是先做范围 A
   的歌曲投影？建议先 A 后 B；A 可立即解决日更随机链路，但不会消除 rating/constants/
   titles 等旧 JSON。
2. OurTaiko 是否按上述 99.97% 口径接受 101627 的空映射和 5 个已知导入问题，并确认
   target 侧支持 skip/allowlist（否则整包拒绝）？4 首无 TJA 歌曲是否允许不进入
   TJA/随机链路？
3. target 侧实际歌曲映射、生产 owner/用户映射由谁提供、何时验收？
4. `catalog.random_v2`/random_v2 状态是否继续保留为旧状态，还是同时纳入清理？
5. 新核心 JSONB `extra` 是否也要求去除？若是，另立 schema 任务，不与本次旧 JSON 清单
   混算。

## 6. 证据与复核入口

- 生产只读统计：`taiko_da2`，run `f7871147-2b02-4316-a7df-3dd104669a0f`。
- 旧库聚合：33 数据集 / 48 MiB / 28,147 行；旧文件 30 个 JSON / 60.9 MiB；
  `/home/sigaer/taiko/songs` 目录 229 MiB。
- QA handoff：
  `/var/lib/taiko-da2-slim-qa/handoff-export-final/manifest.json` 和
  `handoff-reject-final.json`（root-only；含生产来源标识，未复制到仓库）。
- 逐项清单：[da2-old-json-inventory-20261218.csv](da2-old-json-inventory-20261218.csv)。
- 既有字段退出表：[da2-slim-field-disposition.csv](da2-slim-field-disposition.csv)。
- 生产切换记录：[da2-production-cutover-20261218.md](da2-production-cutover-20261218.md)。
- 本轮未修改生产代码、生产库、日更脚本或 systemd 配置；报告提交仅为审计记录。
