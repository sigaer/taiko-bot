# DA2 旧 JSON 退出 Phase 5 生产执行记录（2026-12-18）

## 结论

生产已从 Bot 0.48.2 / Viewer 1.28.31 升级到 **Bot 0.48.4 / Viewer 1.28.33**，并安装、回填了新的 `da2_catalog` 共享核心。旧 `catalog` 表、旧文件与旧发布制品保留；新共享核心是唯一活跃读写核心，旧表冻结为回滚快照。

## 制品与发布

| 组件 | 版本 | 制品摘要 | 路径 |
|---|---|---|---|
| Bot | 0.48.4 | `7ec3bcd556c96518ec0f2e9db420c4c612f64ed0fa028f73fc5d1f90d8286f0e` | `/opt/taiko-da2/bot-0.48.4-7ec3bcd556` |
| Viewer | 1.28.33 | `d9dcf620f1c557d0f7a1d7a1a6b2894bf082ed01f03d35cd70f7ebfe59a5745a` | `/opt/taiko-da2/viewer-1.28.33-pg-d9dcf620f1` |

- 发布清单：`/opt/taiko-da2/publisher/production/release.json`。
- 旧发布清单备份：`/var/tmp/taiko-switch/release-0.48.2.json`。
- runtime/player 未变化：`c46bfa399218143f8598d51c4e5988df8b9f2794778e37c6f9a3e04c29737d10` / `2ec933fb07d8bd7b`。

## 新核心安装与回填

生产运维使用 `catalog_store.install` 与迁移函数，先冻结 catalog timer/titles writer：

- `chart_constant`：6,155 行。
- `rating_const`：63 行；`rating_song`：1,523 行。
- `random_v2`：1 行；`random_v2_increment`：19 行；`ourtaiko_input`：11 行。
- `shared_dataset`：29 个；`shared_item`：14,465 行。
- `alias_action`：0 行。
- 新表/视图/角色权限安装成功。

已应用到生产的函数更新：

- `catalog.refresh_growth_model_slim`：改读新评分文档和新共享 `song_alias`；改为 `SECURITY DEFINER` 供 worker 在共享镜像后刷新。
- `da2_slim.admin_desired_charts`：V2 常数改读 `da2_catalog.chart_constant`。
- `catalog.bot_arcade_cache`：改读写新 shared arcade/city。

## 发布过程中发现并修复的问题

1. `migrate_chart_constants` 遗漏参数绑定，生产首次回填报 `column "s" does not exist`；修复为传 `run_id` 后回填 6,155。
2. Viewer `chart_constant.numeric` 被 node-postgres 读成字符串，`Number.isFinite` 校验导致 V2 接口 503；已将查询列转 `double precision`。
3. Viewer 单曲 V2 查询将 `songKey` 的 text 与 `bigint` 比较，`/api/content/songs/:id/v2` 报 `bigint = text`；已加显式 bigint 转换。
4. 推荐 V2 计算把 `chart_constant` 的 numeric 传给 `_calc_p`，触发 TypeError；`_v2_snapshot` 已转 `double precision`。
5. 新增长模型刷新在旧发布事务外由 worker 调用，最初因 `catalog.growth_model` 权限失败；函数改为 definer 后成功。
6. 首次 Viewer 部署校验失败会自动回滚到 1.28.31；修复后重新构建并部署成功。

## 生产日更结果

- `taiko-da2-catalog.service` 本次运行 `Result=success`、`ExecMainStatus=0`，于 13:06:16 完成。
- 随机增量：`charts to simulate 4`、`published 4`；新 increment 23，旧 increment 19。
- 新表计数：random_increment 23、shared_dataset 29、rating_song 1,523、chart_constant 6,155。
- release revision 更新为 `sha256:04b65f3e5d9a5f74c15a9b6ea69690a21011b1482890b7a29d9a30e719c0d84c`；
  growth model revision 更新为 `062f1223dc1d55149ccdbe013711ce0a97c5fffc434f8541342e1d02207fc653`。

## 生产初步验证

- Viewer HTTPS：`/`、`/api/forum/home`、`/api/account/auth/me`、`/api/content/songs` 均 200。
- Viewer 模拟器：`/api/content/random-v2-constants?songId=1541&difficulty=oni` 返回 mapping、coverage、dataQuality；单曲 `/api/content/songs/528/v2` 200。
- 公共数据集：`song_data`、`song_alias`、`rating_structured_with_ids`、`constants_id_v2` 200；`api/content/titles` 200。
- 公共 API 本地 `:9999/api/song_data` 与 `/api/titles` 200。
- 生产标题服务 923；practice 仍为 13 unconfirmed；Makina 服务 active。
- 最终 Bot 制品部署后，推荐 worker 未再出现此前的 TypeError/CalculationError；日志无新的推荐失败。
- 旧表/旧文件未清理。

## 二次收敛发布（0.48.4 / 1.28.33）

- 新发布链路不再调用旧 `catalog.publish_daily_slim`：
  - Bot 日更直接写新 shared store、`da2_catalog.rating_*`、新 `chart_constant`，再用
    `da2_catalog.publish_release(parent, core_revision)` 更新非 JSON 的 release 表；
  - 称号刷新直接写新 shared；管理端别名直接写新 shared；
  - admin 歌曲发布的 release 计算改走 `da2_catalog.publish_release`；tset 别名后刷新新增长模型；
  - `da2_admin_app` 获得 shared 写权限，`alias_action_id_seq` 获得序列使用权。
- 旧表从此冻结；不再有活跃代码调用旧 `catalog.publish_daily_slim`/旧 alias 发布/旧 admin release 计算。
- 生产 0.48.4 日更：Result=success，随机 0；release 保持
  `sha256:4beb884166b7ac50b6ff0b60fe17c5a862b22ea5788199d47a8c3051217df251`，created_at 更新；
  growth 保持 `8a0ee01d…`。旧 random increment 仍为 19，新为 23，旧表为冻结快照。
- QA 已以真实 worker/bot/admin 角色回滚事务验证：完整新日更（含直接 shared 写入、release、
  growth、append registry）、admin 歌曲发布、tset 别名刷新均成功。

## 数据一致性复核

- 新 `rating_document` 与旧 `catalog.dataset` 的 `rating_structured_with_ids.json` 逐项相等
  （1,523 songs / 63 constants）。
- 29 个共享数据集的新旧原始字节全部相等；新/旧 item 行数均为 14,465。新 store 与旧表
  在这次日更后保持一致（旧表仍是当前回滚镜像）。
- 新 random increment 23 条、旧 random increment 19 条；新增 4 条只在活跃新表，旧随机器
  不包含本次新增。这是旧表保留为快照、不是完整在线镜像的既有边界。
- 新图表常数 6,155 行；旧 constants/V2 仍保留。

## 未完成/边界

- 生产 OurTaiko target 不在本机数据库中（本机无 `ourtaiko_handoff` 目标 schema/database）；真实 handoff 的显式 skip 已在 QA target 验证，生产 target 实际导入/owner 映射仍由 target 侧执行验证。
- 旧 `catalog.publish_daily_slim`、旧 alias 发布、旧 admin release 计算仍在仓库/数据库作为回滚快照工具保留，但已无活跃调用；旧表不再随日更更新。`da2/models.register_growth`、`catalog.seed`、`makina/seed.py` 等维护/种子路径仍引用旧表，不属于常驻服务。
- 年度总结/practice 仍使用 user data 文件；旧 catalog 文件已改为新核心输入。
- B2/B3 未宣称 31 个数据集已彻底清退；旧 `catalog.dataset/item` 仍保留作回滚/旧发布输入。


## 后续热修：Bot 0.48.5（taikoupdate）

- 现象：`taikoupdate` 上游请求成功但更新不可用；PG 日志为 `excluded source` 和
  `new row violates row-level security policy "practice_source" for table "live_receipt"`。
- 原因：六表迁移把无有效当前的来源标记为 excluded，当前绑定仍指向它们；practice evidence
  restrictive 策略仍引用旧 `score.source` 且仅允许 managed。
- 修复：原生绑定更新入口可按需恢复 excluded 来源；四个 practice evidence 表策略改查新
  `da2_slim.score_source`。详见 [taikoupdate-availability-fix-20261218.md](taikoupdate-availability-fix-20261218.md)。
- 生产最终 Bot 0.48.5，SHA-256
  `ae425320d84fd8d0cc9c446f45a58aa7a19764fd304899bbfd6debd1b134d208`；Viewer 保持 1.28.33。
