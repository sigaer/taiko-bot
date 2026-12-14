# DA2 生产运行手册

适用主机为本次迁移主机。当前处于生产库私网运行、外部入口维护状态。所有时间按上海时间。服务与数据库恢复范围以[唯一矩阵](FINAL_DELIVERY_MATRIX.md)为准。

## 入口与边界

|组件|运行方式|限制|
|---|---|---|
|PostgreSQL 16.16|taiko-da2-pg.service，Unix 目录 /run/taiko-da2-pg，端口号 55432，库 taiko_da2|系统标识 7719078179474263129，批次 f7871147-2b02-4316-a7df-3dd104669a0f，不接受 TCP|
|私网总入口|taiko-da2-internal.target，已 enable|依赖 accepted-run.env 与 internal.env。服务各自独立网络空间，端口不在宿主机监听|
|Bot|taiko-da2@bot.service，127.0.0.1 端口 37564|中心模式，无 QQ、OneBot 适配器，不挂入旧 userdata|
|Viewer|taiko-da2@viewer.service，127.0.0.1 端口 3100|Node 24.22.1，Nitro，媒体只读，禁旧数据库，虹2025 关闭|
|成绩与渲染|taiko-da2-read.socket、taiko-da2-compute.socket|仅 taiko-viewer 连接，taiko-worker 按请求处理。前者仅共享读租约|
|后台|taiko-da2@worker、@timer、@sync 三个 service|前两项仅处理内部发布。Sync 每 30 秒检查未决采集，无自动外发|
|保护|taiko-da2-freeze.service、taiko-da2-backup.timer、taiko-da2-watch.timer|旧数据只读、同机基备及 WAL、运行告警。不得停止共享 MySQL、Nginx 或 Miku|

源码工作树位于 /root/.codex/worktrees/da2-postgresql。私网包在 /opt/taiko-da2/final-1214，依赖环境在 /opt/taiko-da2/current。凭据由 systemd 分别装载，不打印、不复制。/home/sigaer/taiko 是保留的生产数据树。旧服务和正式发布链接保持不变。

## 日常检查

在本机以 root 执行。以下命令仅读状态，不产生业务请求。

```bash
cd /root/.codex/worktrees/da2-postgresql/taiko-bot
systemctl is-active taiko-da2-pg.service taiko-da2-internal.target \
  taiko-da2@{bot,viewer,worker,timer,sync}.service taiko-da2-{read,compute}.socket \
  taiko-da2-{watch,backup}.timer
systemctl show taiko-da2@{bot,viewer,worker,timer,sync}.service \
  -p Id -p ActiveState -p NRestarts -p User -p PrivateNetwork
test ! -e /run/taiko-da2-edge.open
test -f /etc/taiko-da2/maintenance
python3 -IB maintenance/da2/production/freeze.py --scope taiko-full --dry-run
journalctl -u taiko-da2@worker -u taiko-da2@timer -u taiko-da2@sync --since '10 min ago' -o cat \
  | grep -E 'completed|deferred|unconfirmed'
```

预期五个实例和两个 socket 均 active。七处冻结均应显示 read-only。检查失败时保持维护，核对 systemd 凭据、挂载、队列和批次。生产 PG 只查汇总，禁止将用户记录、票据、请求体或会话写进证据。

```bash
cd /
runuser -u taiko-pg -- /opt/taiko-pg/16.16/bin/psql -Xw -h /run/taiko-da2-pg \
  -p 55432 -U taiko_db_admin -d taiko_da2 -v ON_ERROR_STOP=1 <<'SQL'
BEGIN READ ONLY;
SELECT system_identifier, current_database(), pg_is_in_recovery() FROM pg_control_system();
SELECT status,count(*) FROM score.outbox GROUP BY status;
SELECT status,count(*) FROM portfolio.outbox GROUP BY status;
SELECT count(*) FROM product.web_data_sync_receipts WHERE log_id IS NULL;
SELECT failed_count,last_archived_time FROM pg_stat_archiver;
COMMIT;
SQL
```

遇到未决回执按操作号、摘要、来源序号和实际提交核对。未知外部效果不得重发。未确认身份继续隔离。不得清队列、删除历史、改写源库或用旧文件回填。检查公网维护只对本机 SNI 发请求，禁止代入用户凭据或自动跳转。重启主机后需重新确认 /run 下的 Nginx 维护覆盖是否仍生效，不能仅凭目标已 enable 判断。

Viewer 的流量聚合仅使用本站 Nginx 日志和 PG admin 表。每分钟桶采用 UTC，日界线为上海时间。游标与汇总在同一事务提交。只检查 viewer_access_v2 的 checkedAt、backlog 和 gapAt。不得打印 IP、访问路径、游标盐值或访客明细。日志轮转时如无法读旧文件，检查是否已标记间隙，不能将缺口误报为访问量为零。历史清理保持关闭。

## 受控停止和冷启动

只在维护窗口使用。先确认当前没有进行中的内部请求。停止控制器收回五个应用角色的 LOGIN，恢复引导 HBA，停止私网目标并核对会话归零。保留 PostgreSQL、发布记录、备份、冻结和入口维护。禁止直接绕过控制器启动旧单元。

```bash
cd /root/.codex/worktrees/da2-postgresql/taiko-bot
env -i PATH=/usr/bin:/bin /usr/bin/python3 -IBu maintenance/da2/final_runtime.py --scope taiko-full --apply stop
```

冷启动前保证旧入口均不活动，停止临时 QA、构建及持有生产路径的进程。预检会核对实例、角色、20 项目录摘要、未决队列和只读挂载。遇到 potential writers 时先核对具体进程，不能直接终止共享程序。启动失败时检查报错，并确认 HBA、角色、服务与内部标记均回到关闭状态。

```bash
cd /root/.codex/worktrees/da2-postgresql/taiko-bot
env -i PATH=/usr/bin:/bin /usr/bin/python3 -IBu maintenance/da2/final_runtime.py --scope taiko-full --dry-run start
env -i PATH=/usr/bin:/bin /usr/bin/python3 -IBu maintenance/da2/final_runtime.py --scope taiko-full --apply start
```

运行中不重复安装。确需重建时，使用报告中已验证的两个迁移提交和独立输出目录。Bot 在仓库根执行 `uv build --offline --wheel --out-dir "$OUT"`。Viewer 使用完整 monorepo 布局，保留同层 packages、上层 schemas 和 taiko-bot 引用，使用锁定依赖，执行 `TAIKO_DA2_BUILD=1 npm run build`。停止后在 Bot 仓库执行 `bash maintenance/da2/production/install-internal.sh "$WHEEL" "$VIEWER_OUTPUT"`。两个参数分别为绝对 wheel 路径和包含 server、public 的 .output 目录。安装器保留此前构建，校验 groupmate 依赖，使用现有 charts。恢复选用匹配当前 PG 契约的已验收制品。遇数据异常先封存现场，在独立目录做恢复验证，不原地覆盖生产库。

目录导入与媒体发布仅用于首次补齐。final_catalog.py 的 --apply 只导入缺失项并核对固定摘要。final_assets.py 要求新目录，final_media.py 仅补两组已验证的 ESE 历史对象。常规启动不重跑导入。不可重跑 QA 建库、测试种子或用旧 song-update 重建目录。

## 正式开放限制

当前没有正式开放授权。未接通的手动成绩写入、曲库自动发布及其他矩阵缺口按原行处理。旧服务的 15 个入口有独立批次禁启条件。仅解除维护会导致后端不可达。正式开放前必须有可用的 PG 对外服务入口、完整内部结果和 Owner 明确开放指令。正式 Bot 沿用 /home/sigaer/taiko-bot/scripts/deploy_taiko.sh VERSION 0，Viewer 沿用自身发布脚本，必须先让正式脚本使用已验证的 PG 入口并隔离未获授权的外部副作用。当前禁止直接执行旧发布脚本、创建开放标记或放行外部连接。QQ、Wahlap、邮件、外部管理登录和回调均需各自授权。虹2025 继续关闭。旧数据处置另需迁移确认与独立清理授权。
