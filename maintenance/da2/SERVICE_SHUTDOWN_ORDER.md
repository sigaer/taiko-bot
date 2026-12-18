# 已执行的停服与再次执行顺序

2026-12-14 15:13:14–15:13:17 上海时间，按 Owner 追加的立即执行顺序，先检查 unit 身份、反向依赖、KillMode、初始状态和 transient 清单。精确停止 taiko-bot、taiko-sync-receiver、taiko-viewer，再停止 public-api、viewer-bridge、song-update、两个业务 timer、OpenClaw 读 socket 和图表适配器。taiko-sync-dispatch.service 为 not-found，实际 ExecStart 是 receiver 的 sync_dispatch_server。没有单独停其它项目。未取得停机前应用级 drain 票据，Bot ExecMainStatus=15、Result=success，不能由此推断外部操作全部完成。当前窗口不能补签成计划顺序执行。

15:13:37 单独暂停 root 的备份条目，保留原文件到 /etc/cron.d/.taiko-admin-backup.da2 并保存摘要。15:14:23 启用 4 个站点的临时只读规则视图（5 个 server 块），先后校验 nginx -t 并平滑 reload，master 仍 1041。初次探测在旧 worker 退出前得到 502/301/405，15:14:32 复测五处均为 503、Retry-After 900、no-store。15:14:48 加只读挂载。15:15:14 为 15 个特定 unit 加 /run 下 ConditionPathExists 保护并重读 systemd。以上为临时状态，重启主机会丢失保护。维护期禁止计划重启，意外重启时先由上游隔离，重新盘点，重新封存。

## 计划窗口

以 MAINTENANCE_EXECUTION_CHECKLIST.md 的单步命令为入口。维护锁、流量控制与数据库授权互相独立。每步检查成功才进入下一步。

1. preflight 核对全量 inventory、共享边界、可用空间、离线恢复和版本回退包。确认备份 cron 单一、原始 SHA、服务配置和链接。复查 systemd 系统与用户层、容器、面板和远端回调。保留维护旁路观察通道。
2. close-edge 移除专用放行标记。edge 由入口负责人确认 Viewer、forum、公开成绩、上传、静态文件、开发者/OIDC、移动端及直连全封，保留 /qqbot-cache/pjsk/。仅当四个片段已在正确 server_name 后、任何重定向前加载时标记才有效。模板见 edge/。在直连 9999、37564 禁止新连接，处理既有长连。用外部无凭据探针和本机 SNI 分别验收。
3. admission 拒绝 CLI、派工、重试、Webhook、OneBot/QQ、自动结算和外部写入。drain 逐项对在途和未知结果签收，连续两轮请求、租约、子进程为零。超时继续封闭，保留 operation_id，不杀共享进程。
4. hold-cron 只移动专用 cron。schedule 确认 cron 已重读、两个清理 service 均空闲，停 timer 及曲库调度。workers 等瞬时和内嵌任务排空，关闭 socket、图表适配、公共 API、同步与 Bridge。常驻 portfolio 子进程由 Bot cgroup 回收，如果没有安全独立退出机制，应在主服务停止前先确认无活动工作并冻结新任务。
5. mains 依次停止 Bot 与 Viewer。freeze 双采样核实 cgroup、进程、监听、可写句柄、应用会话和元数据锁，间隔 30 秒。独立复核事务、MySQL 事件、跨库 SQL、外部写方及共享表。任何未知不得推进到生产切换。

计划脚本拒绝不明单元、反向停止传播、旧定义、失效票据及共享组件异常。不会执行全局 kill、停止 Nginx、停 MySQL、清空队列或清理旧数据。

本轮后续已将维护保护持久化。taiko-da2-pg.service、taiko-da2-backup.timer、taiko-da2-watch.timer 属于独立实例与运维检查，保持运行。不得按名称通配停止。新只读成绩 Worker 的 socket 目前只提供模板，未在生产激活。
