# DA2 旧 JSON 退出 · 完整交付报告（2026-12-18）

> 结论：Phase 0-5 已实施并完成生产部署。当前生产为 **Bot 0.48.5 / Viewer 1.28.33**；
> 0.48.5 是 2026-12-18 后续 `taikoupdate` 热修（见
> [taikoupdate-availability-fix-20261218.md](taikoupdate-availability-fix-20261218.md)），不改变本报告的主体验收结论。
> 新 `da2_catalog`/六表核心是活跃读写源；旧 `catalog` 表、旧文件、旧发布制品作为冻结回滚快照保留，未删除。
> 聊天中的分轮内容是阶段摘要；本文件是合并后的交付报告。

## 1. 范围与已确认决策

- 迁移对象：33 个旧 catalog 数据集（2 个歌曲 + 31 个非歌曲），其中 31 个非歌曲包含
  V2 常量、评分、称号/搜索/别名/位置、成绩线、goku、地图、道场、twso、README 等。
- 旧文件 `/home/sigaer/taiko/songs` 仅保留为离线归档输入；常驻服务不再以它作为目录输入。
- OurTaiko 部分导入已确认：101627 保持外部身份为空；不添加 `da2:101627` 生产映射；
  真实 handoff 的 5 个已知问题由 target 导入侧显式跳过处理。
- 生产重新部署、提交、推送、测试获得授权。旧表、旧文件、旧函数、旧 release 制品在全部验收前保留。
- 完整决策记录见 [da2-json-exit-implementation-20261218.md](da2-json-exit-implementation-20261218.md)
  和 [da2-old-json-audit-20261218.md](da2-old-json-audit-20261218.md) / 审计 CSV。

## 2. 最终生产状态

| 组件 | 版本 | 制品 SHA-256 | 制品路径 |
|---|---|---|---|
| Bot | 0.48.5 | `ae425320d84fd8d0cc9c446f45a58aa7a19764fd304899bbfd6debd1b134d208` | `/opt/taiko-da2/bot-0.48.5-ae425320d8` |
| Viewer | 1.28.33 | `d9dcf620f1c557d0f7a1d7a1a6b2894bf082ed01f03d35cd70f7ebfe59a5745a` | `/opt/taiko-da2/viewer-1.28.33-pg-d9dcf620f1` |

- 发布清单（源）：[maintenance/da2/production/release.json](../maintenance/da2/production/release.json)；
  生产部署副本：`/opt/taiko-da2/publisher/production/release.json`（运行产物，不在 Git）
- 旧发布清单备份：`/var/tmp/taiko-switch/release-0.48.2.json`
- runtime/player 摘要未变：`c46bfa399…` / `2ec933fb07d8bd7b`
- Source HEAD：Bot `373117e`（`migration/da2-postgresql`），Viewer `7afe53f3`（同分支）
- 当前活跃服务：Bot/Viewer/worker/timer/sync/public/catalog timer/titles active；
  最近一次 `taiko-da2-catalog.service` 为 `Result=success`、退出码 0。
- 最近发布 revision：`sha256:4beb884166b7ac50b6ff0b60fe17c5a862b22ea5788199d47a8c3051217df251`；
  growth revision：`8a0ee01d1d30936019c4bdc1984e49748e61c4fed43ebb290758b5753557064`。

## 3. 新核心安装与数据量

生产通过 `catalog_store.install` + 迁移函数安装/回填，旧 catalog 表未删除：

| 新表 | 生产量 |
|---|---:|
| `da2_catalog.chart_constant` | 6,155 |
| `da2_catalog.rating_const` / `rating_song` | 63 / 1,523 |
| `da2_catalog.random_v2` / `random_v2_increment` / `ourtaiko_input` | 1 / 23（起始 19）/ 11 |
| `da2_catalog.shared_dataset` / `shared_item` | 29 / 14,465 |
| `da2_catalog.alias_action` | 已建表 |
| `da2_slim` 歌曲/谱面核心 | 3,001 首 / 12,839 张 |

- 31 个非歌曲数据集的归属：V2 与评分进入 typed 表；其余 29 个进入新 shared store；
  random/OurTaiko 状态进入新 state 表。
- 新评分文档与旧评分 JSON 逐项相等；29 个共享数据集的新旧 item 行数均为 14,465。
- 旧表与旧数据的最终差异边界：旧 random increment 仍为 19，新为 23（新增 4 条只在新表）；
  旧表作为冻结快照保留，不再是持续在线镜像。

## 4. Phase 0-5 交付明细

### Phase 0 — 范围确认
- 确认 33 个数据集、30 个旧文件、OurTaiko 例外清单、旧表/旧文件保留策略。记录于实施文档。

### Phase 1 — 歌曲 JSON 退出
- Bot `153022b`：`random_increment`、`catalog_auxiliary`、Makina catalog 改为使用新核心的
  歌曲/谱面，不再以旧 `song_data.json` 为输入；pending 模拟仍为 4 张。
- 生产日更在 0.48.4 已不再调用旧 `catalog.publish_daily_slim`。

### Phase 2 — 31 个非歌曲数据集
- B1a（Bot `598a292` / Viewer `18a3812`）：新 `chart_constant`；Bot `v2_snapshot` 与 Viewer
  V2 constants 改走新表。
- B1b（Bot `baa72e2` / Viewer `c7007014`）：新 `rating_const`/`rating_song` 与兼容
  `rating_item`/`rating_document`；Bot/Viewer/日更评分读取切新。
- B1c（Bot `9335867` / Viewer `5bfb5613`）：新 `random_v2`/`random_v2_increment`/
  `ourtaiko_input`；`random_increment`、`da2/ourtaiko.py`、`catalog_refresh.py`、Viewer random
  切新。
- B2/B3（Bot `76d8ccb` / Viewer `8ae85767`）：29 个共享数据集进入
  `da2_catalog.shared_dataset/shared_item`；Bot/Viewer/日更/Makina/称号/管理端读取切新。
- 收敛（Bot `84f83f0` / Viewer `7afe53f3`）：
  - 日更/称号刷新直接写新 shared 与新评分/核心；
  - 新增 `da2_catalog.publish_release(parent, core_revision)` 接管 release revision；
  - 管理端别名、admin 歌曲、tset 别名均直接使用新核心；
  - 旧 `catalog.publish_daily_slim` 等保留为回滚函数，但不再有活跃调用；
  - 旧 `catalog.dataset/item` 冻结。
- 新增 `da2/sql/catalog_release.sql`，并更新 `admin_catalog.sql`、`catalog_runtime.sql`、
  `bot_parity.sql` 中的相关函数。

### Phase 3 — 旧文件路径
- tset（Bot `2fb6cba`，序列授权 `ac58b8f`）：center/client 均走 DB 别名服务；不再读写
  `songs/song_alias.json`；日志写入 `da2_catalog.alias_action`。
- Viewer 年度总结（Viewer `ca5c4f5c`）：catalog 输入从 `da2_slim.song_data_item` +
  新 rating 文档生成缓存文件；不再读 `repoRoot/songs/*.json`。
- practice（Bot `674bdb2`）：启动时从新核心生成 `TAIKO_CENTER_ROOT/songs/song_data.json`；
  NativeReader 不再以旧 `songs` JSON 为输入。
- 边界：年度总结/practice 仍使用用户 userdata 文件（用户数据，不是旧目录 JSON）；
  离线/维护工具保留归档用途。

### Phase 4 — OurTaiko 部分导入
- `scripts/ourtaiko_handoff/import_bundle.py` 新增 `--skip-source-song`（可重复）：
  校验前剔除 source song 及其谱面、成绩、外部 ID；报告记录 `skipped_source`。
- QA target 使用 `--skip-source-song 101627` 成功：
  - 应用 3,000 首歌、12,835 张谱面、4,618 个外部 ID、4 sources、318 scores、4 owners；
  - 跳过 1 首歌、4 张谱面（chart 25671–25674）、0 个外部 ID、0 条成绩；
  - QA target 保留 3,001 首歌 / 12,839 张谱面；10101627 外部 ID 数为 0，
    `da2:101627` 未恢复。
- 生产 target 不在本机（无 `ourtaiko_handoff` target schema/database）；target 侧生产导入、
  3,000 首映射、owner/用户映射仍需在 OurTaiko target 实际执行时验证。
- 导出工具仍导出完整 3,001 首；当前部分导入由 target 侧显式 skip 实现。

### Phase 5 — 生产发布、回归与收敛
- 生产先部署 0.48.3 / 1.28.32，随后发布收敛版本 0.48.4 / 1.28.33。
- 已修复并验证的生产问题：
  1. `migrate_chart_constants` 缺少参数绑定；
  2. Viewer 将 `numeric` 读成字符串导致 V2 接口 503；
  3. Viewer 单曲 V2 查询 `bigint = text`；
  4. Bot 推荐 V2 计算 numeric 引发 TypeError；
  5. growth 刷新函数 worker 权限不足（改 SECURITY DEFINER）；
  6. `alias_action_id_seq` 序列权限；
  7. tset 日志序列、管理端 shared 写权限。
- 生产回归：
  - `taiko-da2-catalog.service` 日更成功；0.48.3 日更 published 4 张，0.48.4 收敛日更
    Result=success；release/growth 已更新。
  - Viewer HTTPS、Forum API、单曲 V2、随机常数、公共 song_data/alias/rating/V2 数据均 200；
    本地 public API `/api/song_data`、`/api/titles` 200。
  - 最终 Bot 制品上线后，推荐 worker 日志未再出现此前的 TypeError/CalculationError。
  - QA 以 worker/bot/admin 角色事务回滚验证完整新日更、admin 歌曲发布、tset 别名刷新。

## 5. 回滚点与未清理内容

- 旧 `catalog` schema、旧 `catalog.dataset/item`、旧文件、旧 SQL 回滚函数、旧发布制品均保留。
- 旧表不再由活跃发布链路更新，是冻结快照；旧代码回滚不会看到 0.48.4 收敛后的新日更数据。
- 旧文件 `/home/sigaer/taiko/songs` 未删除；离线工具仍保留只读/归档用途。
- 维护/种子路径 `da2/models.register_growth`、`da2/catalog.py` seed、`makina/seed.py` 仍会
  读取旧表，不属于常驻服务。
- 旧 `catalog.publish_daily_slim`、旧 alias 发布、旧 admin release 计算作为回滚函数保留，
  但无活跃调用。

## 6. 仍需确认/后续动作

1. **OurTaiko 生产 target**：在真实 target 执行
   `--skip-source-song 101627`，核对 3,000 首歌/12,835 张谱面、owner/用户映射及 101627
   无外部 ID。
2. **清理决策**：是否在验收后删除旧表、旧文件、旧函数和旧制品；当前全部保留。
3. **年度总结/practice userdata**：目前仍是用户 data 文件，不属于旧目录 JSON；如要求连
   userdata 也迁移，需另行立项。
4. **生产管理端别名/tset 的真实线上操作**：已在 QA 角色事务中验证，未在生产实际触发；
  生产接口已部署。
5. **旧表回滚语义**：旧表为冻结快照而非实时镜像；若要求实时回滚，需要另外恢复镜像策略。

## 7. 提交索引（migration/da2-postgresql）

Bot 关键提交：`153022b`、`598a292`、`baa72e2`、`9335867`、`76d8ccb`、`95a2f0c`、`2fb6cba`、
`674bdb2`、`ca5c4f5c`（Viewer）、`b1a11bf`、`f47b46d`、`84f83f0`、`d5834e0`、`5b7169b`、`373117e`。
Viewer 关键提交：`18a3812`、`c7007014`、`5bfb5613`、`8ae85767`、`ca5c4f5c`、`7afe53f3`。
（以上为分支历史中相关提交，不表示每个提交都在最后生产制品中单独存在。）

## 8. 索引

- 实施与决策记录：[da2-json-exit-implementation-20261218.md](da2-json-exit-implementation-20261218.md)
- 生产执行记录：[da2-json-exit-production-20261218.md](da2-json-exit-production-20261218.md)
- 旧 JSON 审计：[da2-old-json-audit-20261218.md](da2-old-json-audit-20261218.md)
- 六表状态页：[da2-status.md](da2-status.md)
- OurTaiko 导入脚本：[scripts/ourtaiko_handoff/import_bundle.py](../scripts/ourtaiko_handoff/import_bundle.py)
- QA 部分导入报告：[handoff-partial-qa.json](evidence/handoff-partial-qa.json)
- 生产发布清单快照：[release-0.48.4.json](evidence/release-0.48.4.json)
