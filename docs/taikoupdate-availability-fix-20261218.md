# taikoupdate 更新不可用排查与修复（2026-12-18）

## 现象

- 用户执行 `taikoupdate` / `taikoupdate all` 时，Bot 返回“更新暂不可用，请稍后重试。”
- Wahlap 上游请求本身成功（日志 `wahlap responses [201, 201, 200, 200]`），失败发生在成绩发布/证据写入阶段。
- 生产日志：
  - `wahlap failed RaiseException … da2/wahlap.py:112`（`score.admit_wahlap`）
  - `wahlap failed InsufficientPrivilege … native_wahlap_update.py:84`
- PostgreSQL 日志确认具体错误：
  - `ERROR: excluded source`（PL/pgSQL `score.admit_wahlap`）
  - `ERROR: new row violates row-level security policy "practice_source" for table "live_receipt"`

## 根因

1. **迁移后的来源排除状态**
   - 六表迁移把 229 个“无有效当前”的旧身份标记为 `excluded`。生产有 303 个当前 Wahlap 绑定仍指向这些被排除来源（多绑定共用来源）。
   - `score.admit_wahlap` 调用 `da2_slim.admit_source`，对 `excluded` 来源直接抛出 `excluded source`；因此这些绑定无法再更新。
   - 首个 `excluded source` 错误发生在 11:13，早于 0.48.3 的部署，属于六表迁移遗留，不是旧 JSON 退出收敛发布引入。

2. **practice evidence RLS 策略未跟随六表迁移**
   - `score.live_watch/live_receipt/live_chart/live_shard_source` 上的 `practice_source` restrictive 策略仍引用旧 `score.source`，且 `WITH CHECK` 只允许 `kind='managed'`。
   - 新核心的真实来源（`kind='real'`）发布成绩时要写入 practice evidence，被策略拒绝，表现为 `InsufficientPrivilege`。
   - 策略应检查新 `da2_slim.score_source`，允许未被删除/排除的有效来源。

## 修复

- 新增 `da2_slim.readmit_source(sid)`：仅清除来源的 `excluded` / `exclusion_reason`，不清除 `deleted`，也不改变生命周期限制。
- 仅在绑定/授权验证通过的原生更新入口调用：
  - `score.admit_wahlap`
  - `score.admit_hiroba`
  - `score.admit_proxy`
  - `score.viewer_lease`
  - `score.admit_public` 不调用，保持“excluded 公共 token 被拒绝”的既有规则。
- 将四个 practice evidence 表的 `practice_source` 策略改为引用 `da2_slim.score_source`，允许未删除/未排除的有效来源；`da2/slim/sql/admission.sql`、`source_scope.sql`、`history_cursor.sql` 同步修正。
- Bot 0.48.5 的 `wahlap failed` 日志补充异常文本，便于后续诊断。

## 发布

- Bot 0.48.5，制品 SHA-256 `ae425320d84fd8d0cc9c446f45a58aa7a19764fd304899bbfd6debd1b134d208`，
  路径 `/opt/taiko-da2/bot-0.48.5-ae425320d8`；发布清单 `/opt/taiko-da2/publisher/production/release.json`。
- Viewer 保持 1.28.33，未改动。
- 修复源提交：`a84fcde`（函数/策略/日志），`b2e3d16`（发布清单）。

## 验证

- QA 与生产均以真实 `taiko_bot` / `da2_score_app` 会话在事务回滚中验证：
  - 被排除来源 `admit_wahlap` 通过，`excluded` 被清除；
  - 有效真实来源向 `score.live_receipt` 插入成功；
  - 被排除来源先经过 `admit_wahlap` 后向 `score.live_receipt` 插入成功。
- 生产策略与函数已应用；修复后的函数/策略源文件随仓库提交。
- 生产 public token 的 excluded 拒绝逻辑未放宽。

## 边界

- 现有有排除标记的来源会在下一次绑定用户成功更新时按需恢复，不一次性清除全库排除标记。
- 用户若绑定的来源属于 `deleted` 或 `score.taiko_source_lifecycle`，仍会按既有规则拒绝。
- 此次修复为数据库函数/策略与 Bot 诊断日志更新，无需 Viewer 发布。
