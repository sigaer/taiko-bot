# MY MAKINA R0.5 生产启用

本轮将 R0 `f24223629fb7e16759852bd92898214eab8519e9` 与现有生产主线
`90d7a8e5883b19091ea6b95e7d83467bf94d2353` 合并，发布为 `0.29.0`。
沿用现有 Center Player、QQ 官方机器人和账号绑定。没有独立测试账号准入，
没有新增 Bot、模拟 QQ 客户端或练习室。通用帮助与公开宣传不新增 Makina。

## 运行契约

- 唯一生产服务为 `taiko-bot.service`，服务身份 `root:root`，由 systemd 启动安装包。
- `TAIKO_SONG_PROFILE=center`，私有凭据继续由既有配置提供。
- `/etc/taiko-runtime.env` 设置 `TAIKO_MAKINA_STATE=/home/sigaer/taiko/storage/makina`。
- 目录权限 `0700`，由首条真实 QQ 指令创建 `growth.sqlite3`，文件权限 `0600`。
- 推荐展示收据、Hiroba 来源证据也由 R0 原有实现保存在该目录内。
- 当前绑定和账号切换仍由 Center 权威解析；u0/合并账号拒绝，消息参数不能指定他人成绩账号。
- 首次查询建立当前 Publication 的周计划和成绩起点，接受任务时再冻结独立基线。
- 未知证据继续保持 Unknown，重复结算依赖原有唯一奖励账本实现幂等。

## 发布与回滚

使用既有 memory QA wrapper 执行定向回归与 `scripts/build_release.sh`，
使用 `TAIKO_DEPLOY_BOT_ONLY=1 scripts/deploy_taiko.sh 0.29.0 0` 部署。
不重启 Viewer、Public API、Sync Dispatcher 或推荐 Bridge。

回滚包及私有配置备份位于
`/opt/taiko-bot/rollback/makina-r05-20261202`，仅服务维护身份可访问。
回滚脚本 `rollback.sh` 恢复 `0.28.0` 程序和本轮配置备份，重启 Bot，
不删除、回写或降级 Makina SQLite，也不修改玩家成绩、Publication 或其他数据库。

## 验收口径

39 项定向单元回归通过，覆盖持久化账本、幂等、当前原生绑定、账号隔离、
Publication 校验、接受时基线及 A/B/Unknown 证据。它们只作为回归结果。
没有运行交互练习室、合成玩家端到端验收或全量数值模拟。

生产启动日志分别记录 Matcher 注册、脱敏发送者的真实请求和适配器发送确认。
发送确认表示 QQ API 接受，客户端实际显示仍需用户确认。生产 SQLite 只读检查用于
核对账号档案、任务、接受时基线和奖励流水；不通过终端命令代替真实 QQ 指令。

部署后必须分开记录：QQ 接收、回复确认、客户端显示、真实账号读取、任务生成、
任务接受、实际游玩、成绩同步、奖励入账、重复结算、重启持久化及 u1/u2/u0。
没有发生的步骤标记待验证。缺少实际成绩证据的任务不能记录为成功。
现场脱敏报告与机器可读检查保存在上述私有回滚目录，不保存原始成绩副本。
