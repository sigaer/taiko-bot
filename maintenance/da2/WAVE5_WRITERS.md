# Wave 5 生产 Writer 与调度清单

2026-12-14 上海时间。19:42:49 的进程、冻结及入口检查和 19:43:59 的 unit 取样分别记录在执行包 closed、units、post-seal。停机前 PID 树、端口、读写路径及停止方式见 [现场盘点](MAINTENANCE_INVENTORY.md)。下表记录当前状态，不能沿用停机前 PID 操作。

|范围|潜在写入与当前状态|恢复限制|
|---|---|---|
|taiko-bot.service、子进程 portfolio.worker、Python CLI|主服务 inactive，PID 0。QQ、同步派发、成绩、推荐、练习、Makina 周结算与购买、开关和共享路由未恢复。未发现遗留业务 CLI|禁用旧登录、JSON、SQLite 和消息出口。真实 QQ 无授权|
|taiko-sync-dispatch.service、taiko-sync-receiver.service|前者 not-found，后者 inactive。无另行运行的同步进程。Viewer 派生的 account_sync_cli 也须计入|旧接收器不能恢复。QA 独立 Sync 仅写隔离来源|
|taiko-viewer-bridge.service、taiko-public-api.service|均 inactive。代理可刷新、写 token，读入口也保持关闭|先替换旧入口和 root 身份，再验证隔离端口与外部调用限制|
|taiko-viewer.service、taiko-forum.service|均 inactive。用户、社区、工单、内容、流量、授权与上传未开放|Nuxt 仅在隔离进程启动。后台 source-lifecycle、viewer-traffic 仍被 holdBackgroundWork 禁止。年度报告继续下线，禁用自动生成|
|生产 worker、timer、Outbox 和 Inbox|未安装或启用 Wave 5 常驻业务单元。临时验收进程已退出。生产 score.outbox 0，未关联 product 回执 0|需补齐已登记玩家的观察、推荐投递、自动结算、恢复和失败重试。外部未知回执必须先查证，禁止盲重发|
|taiko-song-update.service|inactive。09:42 曲库、ESE、称号和导出作业停用|不能恢复旧文件发布路径。单独验收新版本发布和错过的执行计划|
|taiko-storage-maintenance、taiko-tmp-cleanup、taiko-qq-delivery-probe-cleanup|三组 service 和 timer 共六项 inactive|核对目标、保留和补跑范围前禁用。旧 taiko-admin-backup cron 未装载|
|openclaw-taiko-read.socket、openclaw-taiko-chart-adapter.service|均 inactive。未发现 read@、年度生成、渲染、计算等额外业务实例|不能恢复旧文件读通道。共享网关和渲染服务不在停止范围|
|Miku 两路共享 Flask|19:42:34 的 5225 PID 4074066、37566 PID 4074025 均运行，监听全地址，两个进程所见 config.json 均只读|保持共享服务。详见 [直连检查](WAVE5_STORAGE.md)|
|共享命令路由、Miku 更新工具、人工 CLI|保留其他业务。三项进程仅 cwd 命中，无额外候选。定点采样不能排除瞬时 CLI|维持写冻结，恢复前复核句柄、作业、调度与专属目录|
|taiko-da2-pg、freeze、backup、watch|PG PID 2248387，taiko-pg。freeze 已启用，检查时 oneshot 非运行态，七个只读保护有效。备份及监控 timer waiting，service inactive|保留运维，未执行整机重启。业务角色全部 NOLOGIN|
|其他基础设施|Nginx、MySQL、cron 活跃，内存监控及 heap timer 保留。独立 OurTaiko 镜像、YumuBot、其他站点不属于业务切换|不停止共享服务，不读取无关凭据，不直连 OurTaiko 数据库|

## 自动投递记录

19:31:34 结束的运行使用临时 systemd 服务和独立角色。在 Worker 与 Timer 的首轮空轮询后，Sync 提交两个仅供本轮使用的未绑定来源。Timer 按 control 中 30 秒周期在第 2 轮交接两项，Worker 在第 31 轮完成两项。逐项核对 operation_id、aggregate_id、sequence、digest 和 effect_ref，后续轮询为空。无外发、奖励或购买。此场景无已登记玩家，不覆盖有历史的游标追赶。

19:42:40 结束的驻留检查在同一封闭环境使用加入 SIGTERM 处理的 wheel。两个服务各启动两次，第一次至少两轮空轮询，第二次确认仍空，均收到 SIGTERM 并正常退出。没有重复创建业务事件。自动投递、退出重启分属两次验证，未进行生产长时间运行或重启主机。
