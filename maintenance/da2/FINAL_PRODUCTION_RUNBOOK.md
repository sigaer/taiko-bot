# DA2 生产运行手册

适用主机为本次迁移主机。正式公网已开放。所有时间按上海时间。服务与数据库恢复范围以[唯一矩阵](FINAL_DELIVERY_MATRIX.md)为准。

## 入口与边界

|组件|运行方式|限制|
|---|---|---|
|PostgreSQL 16.16|taiko-da2-pg.service，Unix 目录 /run/taiko-da2-pg，端口号 55432，库 taiko_da2|系统标识 7719078179474263129，批次 f7871147-2b02-4316-a7df-3dd104669a0f，不接受 TCP|
|服务总入口|taiko-da2-internal.target，已 enable|依赖 accepted-run.env 与 internal.env。五个进程分别由 systemd 守护，单个进程重启不连停其他组件|
|Bot|taiko-da2@bot.service，127.0.0.1 端口 37563|QQ 官方 WebSocket、OneBot 反向 WS，原生国服主动同步。仅正式消息进程使用 Linux root，PG 登录保持 taiko_bot。保留主机网络、ProtectHome、ProtectSystem=strict、空 CapabilityBoundingSet、NoNewPrivileges 和旧库拒绝|
|Viewer|taiko-da2@viewer.service，127.0.0.1 端口 3100|Node 24.22.1，Nitro，媒体只读，禁旧数据库，虹2025 关闭|
|成绩与渲染|taiko-da2-read.socket、taiko-da2-compute.socket|仅 taiko-viewer 连接，taiko-worker 按请求处理。前者仅共享读租约|
|后台|taiko-da2@worker、@timer、@sync 三个 service|前两项仅处理内部发布。Sync 每 30 秒检查未决采集，无自动外发|
|保护|taiko-da2-freeze.service、taiko-da2-backup.timer、taiko-da2-watch.timer|旧数据只读、同机基备及 WAL、运行告警。不得停止共享 MySQL、Nginx 或 Miku|

源码工作树位于 /root/.codex/worktrees/da2-postgresql。验收包在 /opt/taiko-da2/final-1214，依赖环境在 /opt/taiko-da2/current。凭据由 systemd 分别装载，不打印、不复制。/home/sigaer/taiko 是保留的生产数据树。旧服务保留禁启。PG 热修包在 /opt/taiko-da2/viewer-1.28.4-pg。

## 12 月 15 日更新

Viewer 1.28.4 使用 /opt/taiko-da2/viewer-1.28.4-pg-1cd8bbff5e。构建使用 TAIKO_DA2_BUILD=1，避免预渲染时读取本地曲库。恢复到新实例时在 wahlap.sql 之后应用 production/showcase.sql，给 Bot 开放当前运行批次的只读展示字段。先部署 Bot 与计算 Worker，再切换 Viewer。首次从上一版 PG 配置升级时会校验已有配置摘要，启动自检失败时自动恢复该 PG 配置。趋势网页缺失的日测量仅在请求内计算，禁止为出图开启 Worker 写权限。

## 正式发布

在迁移工作树操作，使用已安装制品。首次 PG 开放及当前热修均已执行。仅在需要重新部署时调用下面的入口。旧主分支的同名脚本不适用。

```bash
cd /root/.codex/worktrees/da2-postgresql
taiko-bot/scripts/deploy_taiko.sh 0.47.1 0
taiko-forum/scripts/deploy_forum_web.sh 1.28.4
```

Bot 脚本安装 /opt/taiko-da2/publisher，校验解包摘要，装载隔离子进程依赖及自动任务。Viewer 脚本校验验收包和热修包，按 systemd drop-in 启动，检查公网首页与论坛。Viewer 的 Nginx 配置持久化在 /www/server/panel/vhost/nginx。www 专用套接字 /run/taiko-da2-www.sock 通过 systemd-socket-proxyd 进入 Viewer 的网络空间。静态目录保留已验收构建，未命中的新哈希由当前 Nitro 服务提供。旧论坛通过现有 ACME 账户续证，HTTP 验证目录 /www/wwwroot/taiko-forum-acme。所有 Nginx 改动先用 /www/server/nginx/sbin/nginx -t -c /www/server/nginx/conf/nginx.conf 校验，再对同一配置执行 -s reload。不得停共享服务。

新机恢复须从备份恢复已核验制品、模型目录、PG 数据与凭据。仅在缺失对应对象时按顺序部署 production 下的 random_increment.sql、catalog_refresh.sql、ugc_registry.sql、bot-timeout.sql、wahlap.sql。脚本相对本手册目录。使用独立实例的本机管理角色，不能把导入账户交给应用。既有生产库不重放初始化 SQL。保留 /etc/taiko-da2/maintenance 和 accepted-run.env 的旧服务保护，禁止创建 /run/taiko-da2-edge.open。

## 历史读取与增量续写

12 月 14 日已完成一次性导入。正常部署和重启只使用 PG，不重新读取旧文件。生产版本见 ac51111。按以下顺序处理历史相关故障。

1. 在固定运行批次用 DA2-HISTORY-EVIDENCE.zip 内 state.sql 只读核对。首批 1500 个来源含 23:00:11 之前已续写的 1 个，按 1499 个来源报告时应排除该例。每天新增的成绩不改变原始名单。检查 score.history_recovery 的 files、gaps、matches_current，后者仅比较迁移时当前值。匿名明细与身份对照密钥保存在主机受限目录 /root/da2-history-1214，禁止公开对照文件。
2. score.history_snapshot 记录最初全量及可确认增量。通过源、序号和谱面定位，时间按上海时区处理。完整快照清空旧谱面集合，增量按歌曲与难度覆盖，再执行删除。源标识不可寻址、未来记录和无基线分别隔离。只用已确认的成绩来源，不拿文件时间当游玩时间。
3. 业务读服务在共享租约内把 PG 快照与后续 PG 变更合并，按原文件名去重。匹配基线摘要、完整读回和同源标记同时成立才略过过渡备份。永久替换或删除使用墓碑，禁止修改旧档案。普通读请求不追溯旧提交链。score.business_revision 和 score.business_head 供已有推荐与练习游标继续使用，诊断进度时不可直接比较 score.head 的局部序号。
4. 本批次已按顺序应用 production/history.sql 与 production/history_cursor.sql。仅在恢复缺失的独立数据库时从受保护备份恢复上述表、策略和视图。production/recover_history.py 是离线导入工具，绑定独立 PG socket 及 taiko-pg 对等身份，按 --run、--as-of、--root、--key 确定范围。默认仅预览，--apply 对每个来源做摘要验证和单独提交，拒绝覆盖不同的回执。history_cursor.py 仅提取可验证的旧进度，不参与历史准入。不得挂到服务启动路径。
5. 通过 scripts/deploy_taiko.sh 0.47.1 0 发布已核验的 PG 制品。检查 taiko-da2-read@、taiko-da2-compute@、taiko-da2@worker、taiko-da2-practice 的 score-reader.conf 和 Bot 使用同一制品。对变更来源在隔离的正式 Bot 身份下运行 production/verify_history.py，位置参数是按分区键排序的起止序号。只针对发生变更的来源读回，不重跑全批次。核对 Bot 日志同一追踪号的 incoming、matched、sent，以及成绩写入与两个 Outbox。无正式来信时只做隔离请求，禁止主动向测试群发送消息。

## Bot 消息与国服同步

发布使用 0.47.1 补丁目录 /opt/taiko-da2/bot-0.47.1-2711e6a64d/bot。解包摘要由 publish.py 核对。保留原始制品和系统凭据 taiko-qq、taiko-wahlap，恢复时还需恢复加密凭据对应的主机密钥及 PG 备份。不能用旧 .env.prod 启动服务。QQ 图片由 /var/cache/taiko-da2-qq 发布，公开 URL 前缀不变。

Nginx 只转发 37564 的 /onebot/v11/ws 到本机 37563。/etc/taiko-da2/onebot-peers.inc 记录原客户端来源和 X-Self-ID 的组合，onebot-auth.inc 向本机代理加认证。两文件均为 root 0600。客户端地址变化时按原授权核实并只改该组合，校验 Nginx 后平滑重载。不得公开后端端口。消息路由每进程持有一个 PG 会话，每个适配器账号持有一把会话锁。按存活锁计数，历史行不代表连接在线。

TAIKO_MESSAGE_MODE=live 控制正式通道。internal 只允许独立网络空间和回环监听，不加载生产 QQ 凭据。TAIKO_WAHLAP_USER_SYNC=1 允许当前本人实账号主动拉取。遇到上游故障可以仅暂停此开关并重启 Bot，保留查询、回复及 Viewer。每个来源冷却 180 秒。真实消息核查使用同一随机追踪号关联 incoming、matched、sent 或 failed。sent 只证明发送接口返回，不证明用户已读。

```bash
systemctl show taiko-da2@bot -p ActiveState,SubState,MainPID,NRestarts
journalctl -u taiko-da2@bot --since '15 minutes ago' -o cat | grep -E '^transport |^wahlap '
ss -ntH sport = :37564 | wc -l
systemctl is-active taiko-da2-login.socket
```

Miku 原有 /uploadTaikoLogin 由 sekai-upload 5225 接收。请求仅通过 root 专用 Unix socket 交给短时 worker。续期要求有效原账号和非回退到期时间，新凭据先向上游校验，成功后使用 AES-GCM 加密写 PG。重复提交相同凭据幂等返回，失败保留旧版本。禁止记录正文、token、群号或用户标识。无需人工改任何旧数据文件。其他游戏入口与 Haruki 保持原服务。

生产统计须限定 accepted-run.env 的 TAIKO_DA2_RUN_ID。使用 DA2-BOT-EVIDENCE.zip 中的 counts.sql，向 psql 传入 -v run="$TAIKO_DA2_RUN_ID"。先区分绑定行数与去重来源数。旧清单有记录但未投影的来源禁止自动建档。仅在当前来源与身份验证通过后，首次正式同步将旧当前成绩保留为基线。原封存记录留在 PG 中。检查 score.outbox、portfolio.inbox 与 portfolio.outbox，Timer 每轮每来源只交接一个事件。

## 日常检查

检查正式 Bot 的 MainPID 对应 /proc/PID/status，Uid、Gid 应为 0，CapEff 应全为 0。仅正式 Bot 使用单独挂载的 launch.py。练习任务继续用 taiko-bot，其他服务 UID 不变。查询 pg_stat_activity 中 application_name='da2-bot' 的 usename 应为 taiko_bot。禁止改为数据库超级用户。

歌曲排行和单曲指标使用 /usr/share/fonts/NotoSansCJKSC-Black.ttf。验证服务挂载空间内原字体可读，正文和表头 22、分区 25、标题 32 像素。小咚必须核对五档成就、评级及总游玩数。曲库不可用应报错，不得返回全零卡片。

在本机以 root 执行。以下命令仅读状态，不产生业务请求。

```bash
cd /root/.codex/worktrees/da2-postgresql/taiko-bot
systemctl is-active taiko-da2-pg.service taiko-da2-internal.target \
  taiko-da2@{bot,viewer,worker,timer,sync}.service taiko-da2-{read,compute,www}.socket \
  taiko-da2-{watch,backup,practice,https,catalog}.timer
systemctl show taiko-da2@{bot,viewer,worker,timer,sync}.service \
  -p Id -p ActiveState -p NRestarts -p User -p PrivateNetwork
test ! -e /run/taiko-da2-edge.open
test -f /etc/taiko-da2/maintenance
python3 -IB maintenance/da2/production/freeze.py --scope taiko-full --dry-run
journalctl -u taiko-da2@worker -u taiko-da2@timer -u taiko-da2@sync --since '10 min ago' -o cat \
  | grep -E 'completed|deferred|unconfirmed'
```

预期五个实例和三个 socket 均 active。七处冻结均应显示 read-only。检查失败时隔离故障功能，核对 systemd 凭据、挂载、队列和批次。生产 PG 只查汇总，禁止将用户记录、票据、请求体或会话写进证据。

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

遇到未决回执按操作号、摘要、来源序号和实际提交核对。未知外部效果不得重发。未确认身份继续隔离。不得清队列、删除历史、改写源库或用旧文件回填。公网检查应走正式 DNS 并核验证书。HTTP 200 只说明相应请求通过，涉及授权的账号功能还需查验业务响应。

Viewer 的流量聚合仅使用本站 Nginx 日志和 PG admin 表。每分钟桶采用 UTC，日界线为上海时间。游标与汇总在同一事务提交。只检查 viewer_access_v2 的 checkedAt、backlog 和 gapAt。不得打印 IP、访问路径、游标盐值或访客明细。日志轮转时如无法读旧文件，检查是否已标记间隙，不能将缺口误报为访问量为零。历史清理保持关闭。

## 公网和自动任务

```bash
for path in / /my /forum /api/forum/home /api/account/auth/me /annual /api/account/manual; do
  curl --noproxy '*' --max-time 15 -sS -o /dev/null -w "$path %{http_code} %{remote_ip} tls=%{ssl_verify_result}\n" "https://viewer.sakura-bot.cn$path"
done
journalctl -u taiko-da2-https.service --since '15 minutes ago' -o cat
systemctl list-timers 'taiko-da2-*'
systemctl show taiko-da2-{catalog,https,practice,watch,backup}.service -p Id -p Result
```

首页、个人页、论坛、论坛 API、会话状态预期 200。年度报告 410，人工操作 403。匿名成绩、工单、审核类 API 应拒绝。Miku 登录续期的无效 JSON 对象预期 400，旧成绩令牌入口仍拒绝。

- https.timer 每分钟经公网域名验证 TLS 和页面。失败写入 journal。watch.timer 检查 PG，backup.timer 执行本机备份。没有接入新的对外告警渠道。
- Bot 通过 PG 通知及轮询预计算。TAIKO_R21_STATE 只用作既有材料定位键，ProtectHome 保持开启。Bot 的独立 Python 环境为 /opt/taiko-da2/bot-env。冷计算占用 PG 锁时，只有 taiko_bot 在 taiko_da2 的事务空闲时限为 120 秒。
- practice.timer 每两分钟复核已有游标和更新的成绩头。多绑定、源不匹配、无完整头均不自动结算。检查 practice 的 synchronized、unconfirmed、deferred。不得代用户确认绑定、消费或发送消息。
- catalog.timer 按上海时间 09:42 运行。无数据库凭据的采集进程只请求 OurTaiko 正式 API。输入通过管道交给隔离的 Worker。完整性通过才记录快照，新增 ID 经两份目录一致性检查，归档旧版本、更新目录、模型版本及 UGC 在同一事务完成。失败保留有效版本。旧字段差异不覆盖。新媒体需有可确认的谱面和音频。
- 仅对 PG 新定数行中缺少结果的谱面执行 random_increment.py。固定模拟模型在 /opt/taiko-da2/random-model，来自已验收实验的 experiment_core.py、run_experiment.py 及 inputs/runtime。活动结果以 PG 为准。规则改变时按受影响键另行发布，禁止清空已有结果或整批重算。补算成功才通知 Viewer 载入，无法确认的行继续排除。

## 局部处置

先核对故障组件与依赖。必要时单独执行 systemctl restart taiko-da2@viewer 或对应实例。Viewer 重启期间 socket 排队，代理就绪后转发。若新热修无法运行，可移出 /etc/systemd/system/taiko-da2@viewer.service.d/viewer-pg.conf 至受控备份目录，执行 systemctl daemon-reload 和 systemctl restart taiko-da2@viewer，回到同一 PG 验收构建。保留 Nginx 人工写入拒绝，并单独关闭随机页面。切回已修复构建后恢复该 drop-in。

若发现自动任务错误，仅停对应的 taiko-da2-practice.timer 或 taiko-da2-catalog.timer，检查正在运行的同名 service 及事务结果。处理部署问题不得回退到旧数据源、清空队列或使用历史 final_runtime.py stop 收回全体登录权。冷启动入口为 taiko-da2-internal.target 与 taiko-da2-www.socket。系统重启后逐实例检查活性、只读挂载、定时任务及实际 HTTPS。未经独立授权不启用外部操作，不处置历史数据。
