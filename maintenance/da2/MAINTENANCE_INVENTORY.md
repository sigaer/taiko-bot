# DA2 生产盘点与所有权

**2026-12-14，上海时间。结论为 HOLD。** 15:00–15:11 分批读取生产机 systemd、/proc、ss、Docker、cron、实际 vhost 和数据库元数据。进程与端口于 15:07、15:11 复查。各时间点分开使用。没有调用会刷新成绩、落访问记录或触发同步的业务 API。远端可达性、回调平台、其他主机和所有潜在写者仍需各管理方确认。

Bot 迁移基线 83a42ea，Viewer 迁移基线 f58d5117。运行根 R 为 /home/sigaer/taiko，V 为 R/taiko-forum/taiko_viewer，P 为 /home/sigaer/.taiko-owner-review/BOT-R2.2/段位样式/状态。命令行、映射库、环境路径和文件描述符交叉验证。当前链接指向 /opt/taiko-bot/releases/0.47.0。Viewer 的 Node 来自 /opt/taiko-viewer-runtime/node-v24.22.1-linux-x64，入口 V/.output/server/index.mjs，构建元数据 12-13 00:31:46，工作树 33246128、1.28.1。缺构建与提交的签名绑定。

## 现场进程与停止边界

PID 树从 PID 1 起，除注明外为 root。S 表示 systemctl 精确 stop，数字为 TimeoutStopSec。所有目标 service 使用 control-group，PID 仅供观察。DB 列的“可用”表示调用链存在，未见常驻连接。最后一列对应启动层。

|unit 或来源|进程树、身份、映射|监听与 DB|读写或副作用|停止与恢复|
|---|---|---|---|---|
|taiko-bot.service|1→830975 Python -I -m taiko_bot，0.47.0 →1599493 portfolio.worker|全地址 37564，外部长连接及出站 443，MySQL 可用，SQLite switch.db、wal、shm 已打开|R/userdata、Publication、P 分库、storage/makina、R/storage/data/feature_handler、别名、冷却、output、共享路由、发消息|先停派工并等子进程退出，S45，7|
|taiko-viewer.service|1→323317 Node，**disabled 但 active**|本机 3100，MySQL 10 条|V/.data、R/data/viewer_cache、R/userdata、开放资源、MySQL、OSS、外部 OIDC、邮件、子 CLI、后台任务|排空并关闭内嵌任务，S30，6|
|taiko-public-api.service|1→234635 Python public_api，**0.45.0**|全地址 9999，有外部连接，按需查分|songs、titles、/api/token 写 R/config.json、/api/public-score/by-token 可刷新|S30，6|
|taiko-sync-receiver.service|1→323322 Python sync_dispatch_server，**0.45.0**|本机 3102，配置同 Bot DB 身份|读目标和路径配置。/receive、/dispatch、/score-token 已退役，真实同步经 Viewer → account_sync_cli → Publication/MySQL/远端|S30，4|
|taiko-viewer-bridge.service|1→830863 uvicorn，0.47.0|本机 37565 TLS，无常驻 DB 会话|P、中心成绩、推荐投影，只读接口也封锁|S30，5|
|taiko-song-update.service|1→234643 Python song_update_task，**0.45.0**|无监听，未见常驻 DB|APScheduler 每日 09:42，R/songs、assets、ESE、标题缓存、V/assets/data/title_song_relations.json、远端称号更新|确认作业结束，S30，8|
|openclaw-taiko-read.socket、openclaw-taiko-read@.service|1 监听，实例 taiko-fileread，现场 0 个|/run/openclaw-taiko-read.sock，无 DB|jail 只读绑定 R→/data|封调用端，停 socket，等实例退出，7|
|openclaw-taiko-chart-adapter.service|1→3336660 Python →1522397 unshare →1522398 taiko-tja-read|本机 18794，无业务 DB|公开谱面、隔离临时目录|S15，7|
|taiko-forum.service|disabled/inactive，PID 0|旧 Node 配置|无活动写入|保持关闭，不启用|

## 调度、短命进程和独立写者

- 系统 unit 文件、运行单元、timer、socket、path、scope、/run/systemd/transient 和待执行 job 均查过。taiko-storage-maintenance.timer 05:30、taiko-tmp-cleanup.timer 05:45，均 active/Persistent，对应同名 service 当时 inactive，分别触及存储保留与 /var/tmp。先暂停两个 timer，作业若活跃须等结束。taiko-qq-delivery-probe-cleanup.timer 及 service 禁用或未运行，不启动。恢复第 8 层前核对补跑与新版目标。
- /etc/cron.d/taiko-admin-backup，root 每天 04:15 用 current 的 taiko_admin_backup 读 MySQL、曲库、配置和资源，写 R/data/admin_backups 与日志，含过期处理。检查 /etc/crontab、cron.d、周期目录、用户 spool，仅 root 有 crontab，面板脚本未见 Taiko 引用。未发现 at 队列目录。logrotate 涉及容量日志，保留全局任务。
- root 用户管理器 da2-local-report.timer 活跃，service 空闲，读取两个迁移分支写 /mnt/data/DA2-Wave1/daily，不访问运行根。UID 1005 的 openclaw-gateway 保留，需冻结其 Taiko 指令和重启能力。Docker 四容器未见独立 Taiko 实例。全机 systemd 为 degraded，需单独查失败项。
- transient 清单当时无 Taiko 任务。随时可能出现 taiko-annual-generator-*.service、taiko-annual-renderer-*.service、taiko-tja-calculator.service、read@ 实例，以及 Viewer Python/Chromium、Node、同步、上传、备份和更新子进程。查整个 cgroup、/var/tmp/taiko-annual-workers、租约及孤儿。不能仅看 systemd-run 父进程。Viewer 插件 annual-summary 启动恢复、15 分钟维护及 03:30 后刷新，source-lifecycle 启动与每分钟恢复，viewer-traffic 启动后 5 秒和后续轮询。Bot 工作子进程由主服务管理。
- 未发现另行执行中的业务迁移、导入、修复或备份 CLI。screen 17757→bash 17758 位于 R，bash 1522613 位于 V，adb 839602 位于 R。均 root，adb 本机 5037。仅 cwd 命中，需锁人工操作并复核，严禁按 cwd 杀进程。当前 Python 进程和文件句柄扫描不覆盖两次采样间的短作业。
- Miku 共享上传为 session-1070900.scope 中 1→4074066 和 1→4074025，root，分别全地址 5225、37566。两者同一 miku_bot.cli.sekai_upload Flask app，后者端口由环境覆盖。上传站 /uploadTaikoLogin 代理至 5225，Haruki 代理至 37566。两实例都必须在应用入口阻断 Taiko 路由，写者详见 WRITER_FREEZE_PLAN.md。两进程均保留。
- 共享命令路由见 Miku 736219、maibot-main 1699138 和 Bot 成员文件。Miku 更新进程 1667028 另有 R/.cursor 调试日志路径。miku-bot-cg 与 miku-milky-bot-recovered-20261118 为其他 transient 服务。不得停止共享进程、scope、渲染服务、网关或容器。
- 保留 taiko-memory-monitor 3751671（/var/log/taiko-memory）、taiko-heap-budget.timer 每分钟（/var/lib/taiko/heap-active）、ourtaiko-mirror-sync.timer 每 15 分钟（独立公开分发，service 观察时 failed，/var/cache/ourtaiko-mirror 和 /var/lib/ourtaiko-mirror）。不擅自重试。若新证据显示业务依赖，阻断并重审范围。

## 连接与代理实测

共享 nginx 1→1041→www workers，80/443 等。mysqld 1→1178→2112(mysql)，3306、33060。二者为兼容服务，systemd MainPID=0 不能当作停机。cron 主 PID 3941186。保留 YumuBot 的 127.0.0.1:15432 PostgreSQL，未发现专属 DA2 生产实例。

MySQL 8.0.24，127.0.0.1:3306，taiko 可见 88 张 InnoDB 表。15:01–15:02 的 ss 与 Viewer 自身可见的 processlist 均见 10 个连接，查询时均 Sleep，池上限 10。15:04 Bot 身份自视 0 条，已排除观察连接。两账号不同，均无全局 PROCESS，未证明其他账号为零。默认 /tmp/mysql.sock 连接失败，元数据使用有效本地 TCP 连接，只读聚合，无凭据落盘。

读取 /www/server/panel/vhost/nginx 下生效候选 .conf，未把备份当入口。Viewer 包含静态目录、OIDC、开发者、/api/*、年度和远端 /taiko-api/guide/；forum 包含重定向与 Taiko 缓存。主站另代理公开成绩。hdu 站返回 410，otnet 为独立上游。配置与内存路由、CDN、异机同步目标及外部回调清单需窗口前逐一复验。

## 生产适配增量

新增 taiko-da2-pg.service 以 taiko-pg 运行，PID 2248387 为本次启动时观测值。仅本机 /run/taiko-da2-pg，55432，无 TCP。taiko-da2-watch.timer 和 taiko-da2-backup.timer 分别调度同名检查服务，均无业务角色。taiko-da2-freeze.service 负责重启后的七处只读挂载。路径、凭据和恢复步骤见 PG_PRODUCTION_READINESS.md。维护期间不停止数据库及其检查，先复查 PID 和归档，再按数据库故障流程单独处置。
