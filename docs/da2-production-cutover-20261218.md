# DA2 曲库与成绩六表生产切换记录（2026-12-18）

本记录覆盖 Bot #33 / Viewer #61 的 DA2 六表模型生产切换。切换前代码与隔离验证见
[da2-slim-cutover.md](da2-slim-cutover.md)，生产运行手册见
[FINAL_PRODUCTION_RUNBOOK.md](../maintenance/da2/FINAL_PRODUCTION_RUNBOOK.md)。

## 1. 结论与范围

- 生产 Bot：`0.48.1`，产物摘要 `4d27e0e8…`，路径
  `/opt/taiko-da2/bot-0.48.1-4d27e0e819/bot`。
- 生产 Viewer：`1.28.31`，产物摘要 `cbab297a…`，路径
  `/opt/taiko-da2/viewer-1.28.31-pg-cbab297a43`。
- 生产库：`taiko_da2`，run `f7871147-2b02-4316-a7df-3dd104669a0f`。
- 迁移状态：`committed`，异常 `0`，未映射当前成绩行 `24`（全部显式记录）。
- 六表核心已启用；Bot、Viewer、公共 API、标题刷新、outbox/worker/timer/sync 已切到新路径。
- **旧 `score` / `catalog` 表、旧 release 产物与旧库快照全部保留，未清理、未删除。**
- Bot 0.48.0 在切换窗口内先完成冷部署但被公共 API 健康检查拦住：`/api/song_data`
  返回 500，原因是 `public_catalog_cache._json` 对六表曲库摘要仍调用旧 `catalog._read`。
  已构造 0.48.1（`taiko_bot/public_catalog_cache.py` 对 SLIM 名称走 `catalog._slim_read`）并
  重新部署成功；生产实际版本为 0.48.1。该问题在隔离数据层/TS 验证中未覆盖到 HTTP 路径，
  由生产安装健康检查发现。
- **完整回归未全绿**：09:42 首次正常日更的核心曲库发布成功，但随后
  `random_increment`/`catalog_ancillary` 因 1548/101627 数据问题失败；Bot @bot 在日更后
  持续记录 `Recommendation preparation failed (ValueError)`。详见 §6.1、§7。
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
  成功；Viewer/public/makina 日志在切换后未出现 warning。切换初期（日更前）Bot 日志也无
  warning；日更后 Bot @bot 的推荐预计算错误见 §6.1。
- 旧/新表未清理；截止本记录核对时，`score.outbox` 为 392 delivered + 1 条
  `score.acquire` unknown（sync 报告 `unconfirmed acquisitions 1 upstream disabled`），
  `portfolio.outbox` 仍为 374 delivered；没有新的 `score.published` pending/unknown。
  当前 run 的旧 `score.source` 仍为 2,043 行；新六表来源 2,074、当前成绩 1,158,950、
  快照 57,149、每日测量 39,985。
- 切换后的 base rotation 于 09:33:57 启动、09:39:39 以退出码 0 成功完成，新 base 2.7 GB，
  timer 下一次 09:48:57。备份在每日任务开始前捕获了切换后的新 schema/release 状态。

### 6.1 首次正常日更与全量回归发现

- 09:42:01 `taiko-da2-catalog.service` 启动；09:47:25 `catalog_refresh` 阶段输出
  `PG catalog published: ... song_data.json, song_data_raw.json, ... registered charts: 0`，
  release 更新为 `sha256:c9b4c09c…`、growth 更新为 `2cbc0978…`。核心曲库日更本身成功，
  `/api/song_data` 仍返回 3,001 首，Viewer 首页/歌曲接口仍为 200。
- 接下来的 `random_increment.py` 找到 4 张待模拟谱面，但计算阶段全部被排除：
  1548 hard/oni 为 `IsADirectoryError`（TJA 路径为目录），101627 hard/oni 为 `KeyError`
  （缺少可用外部身份/映射）。最终 `published 0` 并抛出 `RuntimeError('unresolved charts')`，
  `taiko-da2-catalog.service` 以退出码 1 失败；后续 `catalog_ancillary.sh` 未执行。
- Bot @bot 从 09:47:32 起持续记录 `Recommendation preparation failed (ValueError)`；
  至 09:52:55 约 5 分钟 143 条。09:52 重启 @bot 后 09:53:10 起仍立即复现。该路径由
  `taiko_bot/portfolio/monitor.py`/`precompute.py` 调用 `prepare_latest`，当前只记录异常
  类型、无堆栈，根因尚未定位。启动时间与日更新 release 发布时间一致，但不能仅凭时间断言
  二者因果关系。
- 生产新增一条 `score.acquire` outbox 记录（unknown），由 sync 每轮报告未确认采集；
  没有新的 `score.published` 事件。该采集不是六表当前成绩写入，也未改变来源/成绩计数。

## 7. 遗留项与回滚边界

- **旧表/旧数据集**：保留。`catalog.item` 的 `song_data.json`、旧 `score.source` / `current_seal`
  等未清理；清理条件仍见 [da2-slim-cutover.md](da2-slim-cutover.md) §9。
- **生产旧消费者**：`taiko-da2-practice.service` 仍按旧 `score.business_head`/`current_seal`
  路径运行（切换后输出仍为 `practice 13 {'unconfirmed': 13}`）；Makina 的
  `makina/catalog.py` 仍从 `catalog.dataset` 读取旧 `song_data.json`/song_alias/song_id2tjapath。
  它们尚未切换到六表；因此旧表暂时不能删除，生产 Makina 仍会看到旧曲库结果。该两项是本次
  生产切换后最重要的未完成消费者。
- **日更/推荐回归**：`random_increment` 与日更的后续 ancillary 阶段因 1548/101627 失败；
  Bot 的 portfolio/recommendation 预计算在日更后持续 `ValueError`，重启不恢复。这两项是
  生产切换后的未解决问题，不能把六表核心发布成功等同于完整日更/推荐链路通过。
- **完整推荐/PB/每日能力值端到端**：生产完成了旧/新 cohort 成员、rating、lock/edit 集合和
  每日测量写入/FK/策略核对；尚未以真实生产用户会话跑完整推荐算法和所有 UI 路径。生产
  `PrecomputeQueue` 当前处于失败重试状态。
- **OurTaiko / 1548 数据**：真实 bundle 的 `101627` 外部身份缺口仍在，交接验收尚未通过；
  1548 的 TJA 路径为目录、101627 缺外部身份，直接阻断本次日更随机增量和（很可能）推荐
  预计算。六表切换未修改这些数据缺口，需业务/数据侧修复后再验证。
- **每日曲库业务口径**：`catalog_daily` 的 `maintained_fields`/旧 raw 人工覆盖兼容尚未实现；
  上游日更可能覆盖本地手工标题/type 等值，需业务确认。
- **回滚**：旧表、旧 release 产物和旧函数 SQL 均保留；但新服务已经完成 09:47 新核心曲库
  日更写入，并产生了 1 条 `score.acquire`；简单切回旧代码会丢掉这些新记录，不能声称无损
  回滚。若选择回滚，必须停写后按旧函数/旧产物恢复并单独处理新模型日更和采集请求，不能
  直接旧库回放。当前仍保持新服务对外，等待日更数据缺口与推荐失败的处理决定。
- 生产 base rotation 于 09:33:57 启动、09:39:39 成功完成（旧备份目录保留）；09:42 日更
  失败后的重试和后续事件纳入观察记录。

## 8. 证据路径

生产证据保存在 root-only 目录：

`/var/lib/taiko-da2-cutover-20261218/`

包含：迁移/当前/历史/来源/cohort 报告、迁移前冻结状态、旧 schema dump、旧函数与每日测量
回滚 SQL、运行时 smoke 报告、0.48.0 失败日志、0.48.1 与 Viewer 成功日志、旧 release/unit/publisher
备份、产物摘要、首次日更失败日志、备份日志和 Bot 推荐预计算失败样本。报告含生产来源标识，
未复制到仓库。
