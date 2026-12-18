# DA2 曲库与成绩六表生产切换记录（2026-12-18）

本记录覆盖 Bot #33 / Viewer #61 的 DA2 六表模型生产切换。切换前代码与隔离验证见
[da2-slim-cutover.md](da2-slim-cutover.md)，生产运行手册见
[FINAL_PRODUCTION_RUNBOOK.md](../maintenance/da2/FINAL_PRODUCTION_RUNBOOK.md)。

## 1. 结论与范围

- 生产 Bot：`0.48.2`，产物摘要 `9b159b19…`，路径
  `/opt/taiko-da2/bot-0.48.2-9b159b1983/bot`。
- 生产 Viewer：`1.28.31`，产物摘要 `cbab297a…`，路径
  `/opt/taiko-da2/viewer-1.28.31-pg-cbab297a43`。
- 生产库：`taiko_da2`，run `f7871147-2b02-4316-a7df-3dd104669a0f`。
- 迁移状态：`committed`，异常 `0`，未映射当前成绩行 `24`（全部显式记录）。
- 六表核心已启用；Bot、Viewer、公共 API、标题刷新、outbox/worker/timer/sync 已切到新路径。
- **旧 `score` / `catalog` 表、旧 release 产物与旧库快照全部保留，未清理、未删除。**
- Bot 0.48.0 在切换窗口内先完成冷部署但被公共 API 健康检查拦住：`/api/song_data`
  返回 500，原因是 `public_catalog_cache._json` 对六表曲库摘要仍调用旧 `catalog._read`。
  已构造 0.48.1（`taiko_bot/public_catalog_cache.py` 对 SLIM 名称走 `catalog._slim_read`）并
  重新部署成功；当时生产实际版本为 0.48.1。该问题在隔离数据层/TS 验证中未覆盖到 HTTP 路径，
  由生产安装健康检查发现。
- 0.48.2 为诊断生产推荐预计算失败而发布，仅增加异常详情日志；生产实际版本为 0.48.2。
  推荐预计算失败的根因是旧 portfolio batch/head fingerprint 基于旧歌曲行顺序，新核心当前
  内容歌曲行一致但顺序不同；已备份并迁移这些 fingerprint，10:14:30 后不再出现该错误（§6.1）。
- **完整回归未全绿**：六表核心、站点、公共 API、真实用户写入和推荐预计算已恢复；09:42
  首次正常日更的核心曲库发布成功，但 `random_increment`/`catalog_ancillary` 因
  旧 `random_increment` 的 1548/101627 旧投影路径问题失败；practice/Makina 仍读旧表。
  详见 §6.1、§7。
- 切换窗口：2026-12-18 09:17–09:33（站点与写入服务停止，约 16 分钟）。
  生产服务在 09:33 Viewer 部署完成后恢复对外。

## 2. 停写与旧状态

- 停写前确认 `score.outbox` 392 条、`portfolio.outbox` 374 条全部 `delivered`；无 pending/unknown。
- 09:17 停止每日曲库/练习/备份/https timer、公共站点、public/titles/loopback、全部 @ 服务及
  viewer/www/read/compute 等入口；`taiko-da2-internal.target` 保持 inactive；viewer mask。
- 停写后数据库无业务会话；旧表冻结。冻结时旧库大小约 5,894 MB，旧 `da2_slim` 不存在。
- 迁移前旧表：`score.chart_score_compact` 4,585,895 行、`field_value_compact` 2,521,763 行、
  `score.daily_measurement` 39,985 行、旧当前来源身份 2,074 个、旧有效当前 1,841 个、排除 233 个；
  旧 `deleted_file=0`、`deleted_bundle=0`、墓碑 2；历史快照 49,045 行、观察 29,808 行。

## 3. 迁移与数据验证

迁移命令通过 `taiko-pg` 的 peer 连接执行，使用 Bot 0.48.1 的 `da2.slim.migrate`，未使用
`--qa-limit-sources`。最终报告（运行于 `/var/lib/taiko-da2-cutover-20261218/reports/`）：

| 项目 | 生产结果 |
|---|---|
| 迁移状态 / 耗时 | `committed` / 527.456 s |
| 曲库 | 3,001 首、12,839 张谱面、4,618 个外部 ID |
| 来源身份 | 2,074 个；有效当前 1,841；排除 233 |
| 来源 kind / region | real 1,795 / merged 28 / manual 18；cn 1,718 / overseas 69 / unknown 54 |
| 来源 storage kind | current_only 1,300 / managed 541 |
| 当前成绩行 | 1,158,950 |
| 快照 | 57,149（观察 28,552 + 恢复 28,597 + 删除 2） |
| 显式未映射当前成绩行 | 24 |
| 每日测量重映射 | 1,349 / 39,985 |
| 异常 / 无效文档 / 历史基线抑制 | 0 / 0 / 0 |
| 迁移后数据库大小 | 7,215 MB |

迁移后、安装新运行时函数前，按要求在只读事务中执行 `validate`、`validate_history`、
`validate_sources`、`validate_cohort`：

- 当前成绩：旧/新 1,841 / 1,841；`unexpected_missing=[]`；缺行 24 均为迁移报告预期未映射；
  根字段/字段差异均为 0；来源集合无缺失/多余；`song_alias` 93 条一致。
- 历史：旧/新 38,326 / 38,326；名称差异 0；样本 100 / 100 一致。
- 来源元数据：旧/新 1,841；writer/account/mtime/ctime/digest/head 差异 0；无回退。
- PB cohort：旧/新 1,472 / 1,472；最新每日 rating 536 / 536 相等；lock/edit/mixed 集合一致，
  成员缺失/多余 0。
- 每日测量：`remapped=1,349`，与迁移报告 `daily_measurement_updated=1,349` 一致。

## 4. 运行时、权限与发布刷新

- `da2.slim.install_runtime` 安装成功，并保持函数所有权：
  `score.admit_wahlap` / `catalog.append_chart_registry` 为 `taiko_db_admin`；
  `catalog.publish_daily` / `catalog.refresh_growth_model` / 新增 `publish_daily_slim` /
  `refresh_growth_model_slim` / `publish_admin_songs` 为 `da2_catalog_owner`；
  其余 admission 函数为 `da2_score_owner`。
- `score.daily_measurement` FK 已切到 `da2_slim.score_source(id) ON DELETE CASCADE`；
  `block_sealed_*` 策略移除；保留 `loader`、`pinned_run`，新 `runtime` 按
  `current_setting('taiko.run_id')` 限制应用角色。
- 生产只读视图 `da2_slim.song_data_item` / `song_raw_item` 各 3,001 行。
- 运行时写入 smoke（全部在事务内回滚，未留下测试来源/成绩/每日测量/token）：
  - 有效来源 public token admission 返回 `real`；
  - 排除来源 public token 被以 `excluded source` 拒绝；
  - 新每日测量行写入成功（新 FK 与策略）；
  - `catalog.append_chart_registry()` 插入 0；
  - `PUBLIC` 无 `da2_slim` usage / admission execute；应用角色测得的目录视图/追加权限通过。
- release/cache 刷新：`catalog.publish_daily_slim(parent, '{}'::text[], '{}'::bytea[], NULL,
  core_revision)` 由 `taiko_worker` + `da2_catalog_app` 成功提交；
  parent `sha256:59ce9754…` → release `sha256:5244b8ce…`；
  growth `db2f7d35…` → `150e49f7…`；core revision `sha256:bbdf00db…`。
- 随后 09:42 的首次正常日更把新的核心曲库提交为 release `sha256:c9b4c09c…`、
  growth `2cbc0978…`；该日更的核心发布成功，但其后的随机增量阶段失败（§6.1）。
- 迁移前旧函数定义与旧每日测量策略/FK 已恢复到专用 SQL 备份；旧表未改。

## 5. 冷部署与公开切换

1. **Bot 0.48.0 冷部署失败**：使用 `TAIKO_DA2_COLD=1`，跳过发布脚本对“旧服务必须 active”
   的前置检查，并在 Bot 阶段不启动内部 target。Bot/worker/timer/sync 与 public/titles 已以
   0.48.0 启动，但 `install-public.sh` 的 `/api/song_data` 健康检查发现上述 500。未动旧表、
   未清数据。
2. **Bot 0.48.1 冷部署成功**（09:32:34）：更新 `taiko.pth`、各 systemd drop-in、Bot/worker/
   timer/sync、public/titles、loopback、login/account socket 与周期 timer；内部 target 保持
   inactive，等待 Viewer 产物。
3. **Viewer 侧**：在 target 启动前写入新 `viewer-pg.conf`/`viewer-internal.conf`（直接调用
   发布器的 `install_unit`，不启动旧 Viewer），解除 viewer mask，启动 internal target。
   Viewer 以 1.28.31 启动；安装 TJA runtime 指向新产物；随后按标准脚本部署 Viewer 1.28.31。
   因文件已预先装载，`deploy_patch` 的幂等检查提前返回；其随机映射健康检查与 TJA 安装由
   本次操作单独执行并验证。
4. **恢复**：启动 loopback worker/sync 服务、确认 login socket（Bot 发布器已启动）、重新
   启动 backup timer。www/public API 健康检查通过后站点恢复。

## 6. 切换后核对

- 站点：`https://viewer.sakura-bot.cn/`、`/api/forum/home`、`/api/account/auth/me`、
  `/api/content/songs` 均返回 200，TLS 验证 0；`/api/content/songs` 3,001 首；公共 API
  `/api/song_data` 3,001 行且全部带 aliases；`/api/titles` 923。
- 随机 V2 常量接口：`mapping=song_id+difficulty`、`total=1`、覆盖率
  eligible 6,129 / simulated 6,169，校验通过。
- 公共成绩入口：对无效 token 返回 401 `invalid_token`；有效/排除 token 的新 admission 契约
  已在事务内验证。生产 `taiko-da2-public-score.socket`、`taiko-da2-titles`、`taiko-da2-public`、
  `taiko-da2-makina`、read/compute/dashboard/login/account/loopback 套接字与 loopback 服务均为
  active；`taiko-da2-internal.target` active。
- Bot 端口 37563、公共 API 9999、Viewer 3100 正常监听；`taiko-da2-https.service` 周期检查
  成功；Viewer/public/makina 日志在切换后未出现 warning。Bot @bot 的推荐预计算错误已在
  0.48.2 诊断后修复，见 §6.1。
- 旧/新表未清理；截止 10:15:36，`score.outbox` 为 394 delivered（375 `score.published` +
  19 `score.acquire`）+ 2 条 `score.acquire` unknown（sync 报告未确认采集、upstream disabled）；
  没有 `score.published` pending/unknown。`portfolio.outbox` 仍为 374 delivered。
  当前 run 的旧 `score.source` 仍为 2,043 行；新六表来源 2,074、当前成绩 1,158,956
  （较迁移后 +6，来自真实用户写入）、快照 57,151（+2）、每日测量 39,987（+2）。
  真实用户写入已进入新模型，旧表未被改写。
- 切换后的 base rotation 于 09:33:57 启动、09:39:39 以退出码 0 成功完成，新 base 2.7 GB，
  timer 下一次 09:48:57。备份在每日任务开始前捕获了切换后的新 schema/release 状态。

### 6.1 首次正常日更与全量回归发现

- 09:42:01 `taiko-da2-catalog.service` 启动；09:47:25 `catalog_refresh` 阶段输出
  `PG catalog published: ... song_data.json, song_data_raw.json, ... registered charts: 0`，
  release 更新为 `sha256:c9b4c09c…`、growth 更新为 `2cbc0978…`。核心曲库日更本身成功，
  `/api/song_data` 仍返回 3,001 首，Viewer 首页/歌曲接口仍为 200。
- 接下来的 `random_increment.py` 找到 4 张待模拟谱面，但计算阶段全部被排除：
  1548 hard/oni 为 `IsADirectoryError`（旧 `random_increment` 读取的旧 `catalog.item`
  `song_data.json` 行中 1548 的 `tja_path`/`resource_source` 为空，解析到 charts 根目录），
  101627 hard/oni 为 `KeyError`（旧 `song_data.json` 行缺少 `tja_path` 键，不是外部身份为空
  导致）。最终 `published 0` 并抛出
  `RuntimeError('unresolved charts')`，`taiko-da2-catalog.service` 以退出码 1 失败；后续
  `catalog_ancillary.sh` 未执行。
- 1548 说明：歌曲为 **よ～い！スターと！トビダスクール**（Yoi Start Tobidaschool，
  2026-12-16 新曲，流行音乐，OurTaiko ID `c06224687edf92c10a011d0ec5b5b747`，国服未收录/
  海外候选）。新六表 `da2_slim` 中 `tja_path` 为
  `04 Children and Folk/Yoi Start Tobidaschool/Yoi Start Tobidaschool.tja`，实际 `.tja`/`.ogg`
  文件位于 `/opt/taiko-da2/runtime/charts/ese/04 Children and Folk/Yoi Start Tobidaschool/`
  （日更于 09:46 拉取）；**新核心的 TJA 文件是有效的**。问题在于旧 `random_increment` 仍读
  旧 `catalog.item` 的 1548 行，且该行 `tja_path`/`resource_source` 为空；新核心该行的
  `resource_source` 也是空，迁移旧 consumer 时需把空值按 `ese` 处理。
- 101627 说明：歌曲为 **KAИNABI**（2026-12-17 新曲，南梦宫原创，non_arcade，
  `shelf_status=2`）。`song_external_id` 中没有它的记录（`ourtaiko_ids` 也为空），但新核心
  `da2_slim` 的 `tja_path` 为 `09 Namco Original/KAИNABI/KAИNABI.tja`，实际文件位于
  `/opt/taiko-da2/runtime/charts/ese/09 Namco Original/KAИNABI/KAИNABI.tja`（7125 B，
  09:46 拉取）。旧 `random_increment` 读的旧 `catalog.item` 行连 `tja_path` 键都没有，所以
  报 `KeyError`；这也不是“外部身份为空”导致的。外部身份为空只影响 OurTaiko handoff/真实
  bundle 的导出/导入；内部 runtime 和随机增量可以使用内部 song ID 与该 TJA 文件。
- **推荐预计算错误（独立问题，已修复）**：Bot @bot 实际从 **09:31:08**（Bot 0.48.0 冷部署后，
  早于 09:42 日更）开始记录 `Recommendation preparation failed (ValueError)`；09:47 的日更
  时间重合不是触发原因。09:57 标准滚动部署 0.48.2（仅增加异常详情日志，站点不停），随后
  定位为
  `publication_state.validate` 的 `conflicting publication identity`：`portfolio.live_batches`
  49 个 scope 的 52 行及 `portfolio.live_publication_head` 11 行的 fingerprint 仍是旧歌曲
  行顺序的摘要；新旧当前文档的顶层字段与歌曲行集合完全一致，仅歌曲列表顺序不同，因此
  同一 snapshot/sequence 下 digest 不同。09:52 重启无法解决。
- 修复：10:13–10:14 在备份 `portfolio.live_batches` 316 行和
  `portfolio.live_publication_head` 62 行后，将 49 个 scope 的 52 行 batch 和 11 行
  publication head fingerprint 迁移为新核心 canonical digest；batch material/baseline/state
  保持原值。09:31 起累计失败约 546 条，迁移后从 10:14:30 起 `Recommendation preparation
  failed` 计数为 0，真实用户写入（+6 chart_score、+2 snapshot、+2 daily measurement）和
  portfolio precompute 继续运行。旧表未变。
- `score.acquire`：生产有 2 条 unknown 采集记录（19 条已 delivered），由 sync 每轮报告
  未确认采集、upstream disabled；没有新的 `score.published` pending/unknown。采集不是六表
  当前成绩写入。

## 7. 遗留项与回滚边界

- **旧表/旧数据集**：保留。`catalog.item` 的 `song_data.json`、旧 `score.source` / `current_seal`
  等未清理；清理条件仍见 [da2-slim-cutover.md](da2-slim-cutover.md) §9。
- **生产旧消费者**：`taiko-da2-practice.service` 仍按旧 `score.business_head`/`current_seal`
  路径运行（切换后输出仍为 `practice 13 {'unconfirmed': 13}`）；Makina 的
  `makina/catalog.py` 仍从 `catalog.dataset` 读取旧 `song_data.json`/song_alias/song_id2tjapath。
  它们尚未切换到六表；因此旧表暂时不能删除，生产 Makina 仍会看到旧曲库结果。该两项是本次
  生产切换后最重要的未完成消费者。
- **日更 ancillary 回归**：`random_increment` 与日更后续 ancillary 因 1548/101627 旧投影
  路径问题失败；
  核心曲库 `catalog_refresh` 已成功发布，但 `taiko-da2-catalog.service` 未完成，
  `catalog_ancillary.sh` 未执行。该失败与已修复的推荐预计算 fingerprint 冲突无关。
- **完整推荐/PB/每日能力值端到端**：生产 PB cohort/rating、lock/edit、每日测量写入/FK
  已核对；portfolio/recommendation 预计算在 fingerprint 迁移后已恢复、真实用户写入与
  precompute 正常。尚未以真实生产用户会话跑完整推荐算法和所有 UI 路径。
- **OurTaiko / 1548 / 101627**：`101627` 的外部身份缺口仍在，交接验收尚未通过；但它可以
  暂时保持为空供内部 runtime 使用，不能把“内部运行”说成 handoff 已完成。1548/101627 的
  日更失败来自旧 JSON projection：1548 旧 `song_data.json` 空 `tja_path`（新核心路径与
  `ese` 资源文件均存在）；101627 旧 `song_data.json` 缺少 `tja_path` 键（新核心路径与
  `ese` 文件也存在）。新核心 `resource_source` 为空，迁移旧 consumer 时需按 `ese` 处理。
  两者都不需要在随机增量中使用外部身份；外部身份为空只阻断 OurTaiko handoff/真实 bundle
  的导出导入。推荐预计算已在独立修复后正常运行。
- **每日曲库业务口径**：`catalog_daily` 的 `maintained_fields`/旧 raw 人工覆盖兼容尚未实现；
  上游日更可能覆盖本地手工标题/type 等值，需业务确认。
- **回滚**：旧表、旧 release 产物和旧函数 SQL 均保留；但新服务已经完成 09:47 新核心曲库
  日更，并收到真实用户写入（来源数不变、chart_score +6、snapshot +2、每日测量 +2）及
  采集请求；简单切回旧代码会丢掉这些新记录，不能声称无损回滚。若选择回滚，必须停写后按
  旧函数/旧产物恢复并单独处理新模型日更、用户数据和采集请求，不能直接旧库回放。当前仍
  保持新服务对外，等待旧 `random_increment` 迁移（1548/101627 旧投影）和旧消费者迁移决定。
- 生产 base rotation 于 09:33:57 启动、09:39:39 成功完成（旧备份目录保留）；09:42 日更
  失败后的重试和后续事件纳入观察记录。

## 8. 证据路径

生产证据保存在 root-only 目录：

`/var/lib/taiko-da2-cutover-20261218/`

包含：迁移/当前/历史/来源/cohort 报告、迁移前冻结状态、旧 schema dump、旧函数与每日测量
回滚 SQL、运行时 smoke 报告、0.48.0 失败日志、0.48.1/0.48.2 与 Viewer 成功日志、旧
release/unit/publisher 备份、产物摘要、首次日更失败日志、备份日志、Bot 推荐预计算失败及
修复后样本、`portfolio.live_*` 迁移前完整备份与迁移脚本。报告/备份含生产来源标识和用户
材料，仅保存在 root-only 目录，未复制到仓库。
