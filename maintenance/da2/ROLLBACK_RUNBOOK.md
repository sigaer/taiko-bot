# 回滚与维护撤销

任何检查失败都保持维护。禁止以启动旧服务验证数据是否一致。收集旧水位、PG 写入账本、外部事件和部署版本，按窗口存证。回退会改变生产状态，本次没有执行。

## 已登记的窗口

从任一已完成前进步骤经 hold → reclose → isolate → reconcile → legacy → resume → restore-cron → reopen → verify-old。逐步运行清单内命令，单步检查 policy.GATES 和前序回执。服务转换未完成时只能核对原步或转 hold。绝不调用 restart、全局 kill、数据库 stop 或批量重置。

1. hold 关闭专属入口并暂停 cron。核实反代 503 和直连限制，阻断回调及派工，排空短请求与事务，封存请求、租约、重试和未知操作。reclose 按白名单收回服务，检查 cgroup、端口、timer、socket 和共享进程。
2. 若已接入生产 PG，先禁用部署和 loader，再由 taiko-pg 执行 `python3 -m da2.ops.watch --scope taiko-full --dry-run isolate` 核范围，授权后改用 --apply。只对经核准的五个独占角色 NOLOGIN。已存在的连接不会被该操作断开，必须等池关闭，复查 pg_stat_activity、pg_prepared_xacts、后台调度和复制槽。异常退出时先查角色状态，不能假设 NOLOGIN 已回滚。仍有会话不放行。保存最后 LSN、时间线、事件号、备份和写后差量，禁止覆盖。
3. 无 PG 新业务写入也要用审计证明。逐域对照 15 个源摘要，核实晚到同步、消息投递、账户撤销、库存和奖励。若有 PG 独有事件，保持旧源只读，离线恢复到独立副本，在业务许可后按原操作号和逆向映射修复，二次读回，确认没有重复外部效果。逆向映射未覆盖或需舍弃事件时禁止回切。reconcile.legacy-parity 含 window、整数 pg_effects 等于 reverse_verified、unknown 和 unmatched 为零、完整 domains 每域 expected 与 legacy SHA-256 一致。没有自动放弃新写的分支。
4. legacy 仅在独立审批和同态证明后，按原角色恢复旧库网络与凭据引用，连接后只读检查库名、时区、账号、表数量和水位。确保 PG 仍不可写。按原构件版本和服务身份启动，先无后台检查，再 resume。restore-cron 只恢复原摘要匹配的 Taiko 备份条目。reopen 前检查仅一套 Writer、虹2025 下线限制仍有效、共享网站健康。verify-old 循环检查会话、回执、报警、调度和旧源写入归属。恢复 PG 时另开验收，禁止同时打开两端。

## 本轮立即停机的差异

本轮没有自动化检查点，禁止补造 preflight、freeze 或伪造批准。生产 PG 未创建，无须对其他库执行 isolate。需在现场重核后接入专用恢复流程。先用 inspect 和独立复核记录现状，保持四个入口关闭。以下为现场处理边界。

- 复核 /root/da2-window-20261214 中的 readonly、cron.sha256、edge.sha256，原启动版本、运行文件、运行用户与旧部署归档。public-api、sync-receiver、song-update 原来映射 0.45.0，current 为 0.47.0，回退须逐 unit 固定原版本，不改全局软链。旧版也必须封住年度报告，未具备时不能放开。
- 回旧库要先证明一致，按七个对象逐一核对 mount ID、源 inode、目标和只读标志，确认没有下层挂载漂移，再精确 umount 本次自绑定。保持维护和共享上传隔离，不递归、不强制、不懒卸载。转 PG 时保留旧路径隔离。
- 只移除本次生成、内容严格匹配的目标 unit 的 99-da2-maintenance.conf，逐层 daemon-reload 后检查 Condition 与依赖。不要提前删 /run/taiko-da2-maintenance 或解除全部保护。确认旧触发器不会误启动。旧 cron 仅用 fences.cron 和原哈希核回。
- 入口仍为临时覆盖时，先用受控标记放行并探测。必要时立即关闭。准备永久结束后，逐一核原始与临时片段 SHA、挂载归属，live_edge.overlay 的 undo 流程先测 nginx -t，卸下四个精确覆盖，复核并平滑 reload。确认 master 未换、其他站点及 Taiko 路由正确。没有全局替换配置、强制卸载或重启主机的步骤。
