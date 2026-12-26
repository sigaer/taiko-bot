# DA2 生产运行手册

适用主机为本次迁移主机。正式公网已开放。所有时间按上海时间。服务与数据库恢复范围以[唯一矩阵](FINAL_DELIVERY_MATRIX.md)为准。

## 入口与边界

|组件|运行方式|限制|
|---|---|---|
|PostgreSQL 16.16|taiko-da2-pg.service，Unix 目录 /run/taiko-da2-pg，端口号 55432，库 taiko_da2|系统标识 7719078179474263129，批次 f7871147-2b02-4316-a7df-3dd104669a0f，不接受 TCP|
|服务总入口|taiko-da2-internal.target，已 enable|依赖 accepted-run.env 与 internal.env。五个进程分别由 systemd 守护，单个进程重启不连停其他组件|
|Bot|taiko-da2@bot.service，127.0.0.1 端口 37563|QQ 官方 WebSocket、OneBot 反向 WS，原生国服主动同步。仅正式消息进程使用 Linux root，PG 登录保持 taiko_bot。保留主机网络、ProtectHome、ProtectSystem=strict、空 CapabilityBoundingSet、NoNewPrivileges 和旧库拒绝|
|Viewer|taiko-da2@viewer.service，127.0.0.1 端口 3100|Node 24.22.1，Nitro，媒体只读，禁旧数据库，虹2025 关闭|
|成绩与渲染|taiko-da2-read、taiko-da2-compute（各一对 .socket/.service）|仅 taiko-viewer 连接。常驻父进程只载入代码（da2/ops/warm.py），每个请求由独立的 taiko-worker 子进程处理后退出。前者仅共享读租约。账号操作 taiko-da2-account 相同，以 taiko-sync 运行|
|后台|taiko-da2@worker、@timer、@sync 三个 service|前两项仅处理内部发布。Sync 每 30 秒检查未决采集，无自动外发|
|保护|taiko-da2-freeze.service、taiko-da2-backup.timer、taiko-da2-watch.timer|旧数据只读、同机基备及 WAL、运行告警。不得停止共享 MySQL、Nginx 或 Miku|

以两仓库的 `migration/da2-postgresql` 分支及 Bot 的 `maintenance/da2/production/release.json` 为准。该文件固定 Bot、Viewer 及启动程序的摘要。依赖位于 `/opt/taiko-da2/runtime` 和 `/opt/taiko-da2/current`。`/opt/taiko-da2/bot-env/bin/python -IB` 供无人值守作业和隔离探针使用。`runtime/bot` 是服务内部的只读挂载点。由 systemd 分别装载凭据，Viewer 通过 `LoadCredential=bilibili-session` 只读接收首页动态所需的会话。保持 `ProtectHome` 和旧服务禁启状态。

恢复时保留已核验的 Node、Python 依赖、图表、字体、静态谱面和练习模型。`runtime/charts` 可能是指向同机已有谱面库的链接，备份与清理前先确认其目标。首次内网安装的 `install-internal.sh` 依次接收 Bot wheel、Viewer 构建目录和已核验的 Node 与 Python 依赖目录，后者含 `node` 与 `lib`。仅更新业务版本时走正式发布。Viewer 使用 `TAIKO_DA2_BUILD=1` 构建。

## 正式发布

0.47.5 在空目录用跟踪的源码和 config/makina 的五份规则生成 wheel。保留 0.47.4 的 sakura_command_routing 和私有 sakura_taiko_core 0.1.1 基线，排除字节码。将同一提交下 packages/sakura-taiko-core/core/recommendation/ 的 center.py、estimator.py 和 target_score.py 一并放入 bot/sakura_taiko_core/recommendation/，逐文件比对，并在实际计算子进程确认 _SUPPORTS_EVIDENCE 为真。整包核对 release.json 后发布。共享运行库保持不变。后续构建保留这三个模块，直到正式 Core 依赖包含同一实现。见[普通推荐隔离对照](../../docs/recommendation-r3-grouped.md)。

[曲库适配器](production/makina/README.md)独立安装。一次性发布工具 final_assets.py 的写入模式从独立的 --source 获取两套准备好的素材。已发布曲库只作读取，日常增量由原 ESE 日更负责。离线任务要写 Git 树时使用 ese_audio_sync.temporary_checkout() 的临时目录。

在迁移工作树操作，使用已安装制品。首次 PG 开放及当前热修均已执行。仅在需要重新部署时调用下面的入口。旧主分支的同名脚本不适用。

```bash
cd /root/.codex/worktrees/da2-postgresql
manifest=taiko-bot/maintenance/da2/production/release.json
bot=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["bot"]["version"])' "$manifest")
viewer=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["viewer"]["version"])' "$manifest")
taiko-bot/scripts/deploy_taiko.sh "$bot" 0 && taiko-forum/scripts/deploy_forum_web.sh "$viewer"
```

Bot 脚本安装 /opt/taiko-da2/publisher，校验解包摘要，装载隔离子进程依赖及自动任务。Viewer 脚本校验验收包和热修包，按 systemd drop-in 启动，检查公网首页与论坛。Viewer 的 Nginx 配置持久化在 /www/server/panel/vhost/nginx。www 专用套接字 /run/taiko-da2-www.sock 通过 systemd-socket-proxyd 进入 Viewer 的网络空间。静态目录应指向清单指定的 Viewer 制品。旧论坛通过现有 ACME 账户续证，HTTP 验证目录 /www/wwwroot/taiko-forum-acme。所有 Nginx 改动先用 /www/server/nginx/sbin/nginx -t -c /www/server/nginx/conf/nginx.conf 校验，再对同一配置执行 -s reload。不得停共享服务。

新机恢复须从备份恢复已核验制品、模型目录、PG 数据与凭据。核对 production/current_binding.sql 的当前项约束和 production/sync_logs.sql 的 JSONB 与签名列。旧 PG 备份如仍有节点引用，先使用支持两种回读格式的 Viewer，按 scripts/backfill_sync_logs.ts 的预检和应用步骤处理当前授权批次并比对签名，再切换到直接回读的版本。仅在缺失对应对象时按顺序部署 production 下的 random_increment.sql、catalog_refresh.sql、ugc_registry.sql、bot-timeout.sql、wahlap.sql。脚本相对本手册目录。使用独立实例的本机管理角色，不能把导入账户交给应用。既有生产库不重放初始化 SQL。保留 /etc/taiko-da2/maintenance 和 accepted-run.env 的旧服务保护，禁止创建 /run/taiko-da2-edge.open。

### 数据库模型迁移的冷启动

数据库 schema 迁移期间旧代码不能继续写入，且正常发布入口要求原服务 active，不能直接复用。2026-12-18 的六表切换使用了 `TAIKO_DA2_COLD=1`。

以下步骤保留当时经过。R2 增长迁移只按[专用手册](../../docs/makina/r2-round3-runbook.md)操作。新版 Bot 冷切换须另带批准的阶段、完整 SHA-256、版本和安装目录，保护回退还需已核验的私有声明。旧的单行命令不能单独用于 R2。

1. 停写：停止 catalog/practice/backup/https 等 timer 和全部业务套接字、Bot/worker/timer/sync/viewer、public/titles/loopback/www；保持 `taiko-da2-pg` 与旧表。保留旧函数、旧策略/约束和旧发布清单的 SQL/systemd 备份；记录 outbox 与当前 release。
2. 以迁移账号完成 `da2.slim.install`（空 schema 首次）、`migrate`、只读 `validate*`、`install_runtime` 和空名称 `catalog.publish_daily_slim` 刷新；不得使用 `--qa-limit-sources`。
3. `TAIKO_DA2_COLD=1 taiko-bot/scripts/deploy_taiko.sh "$bot" 0`。Bot 冷模式跳过“旧服务必须 active”的前置检查，并跳过 Bot 阶段启动 `taiko-da2-internal.target`；它只启动 Bot/worker/timer/sync、public/titles、loopback、account/login socket 和周期 timer。
4. 在启动 target 前，用发布器的 `install_unit` 预装新 `viewer-pg.conf`/`viewer-internal.conf`，解除 viewer mask，启动 target，安装 TJA runtime；随后走标准 Viewer 发布。因 Viewer unit 已预装，`deploy_patch` 可能幂等提前返回，此时必须单独执行随机映射健康检查和 `install-tja.sh`。
5. 恢复 loopback worker/sync 服务与 backup timer，核对 public/Viewer/TLS、outbox、旧表未改写、周期任务和日志。生产切换后旧消费者（practice/Makina）尚未切到六表，旧表仍保留，禁止清理。
6. 核对 portfolio/recommendation：旧 `portfolio.live_batches`/`live_publication_head` 的 publication fingerprint 若基于旧歌曲行顺序，而新核心当前文档歌曲行内容一致但顺序不同，`publication_state.validate` 会报 `conflicting publication identity`。须先完整备份，核对顶层字段和歌曲行 canonical 内容一致后再迁移 fingerprint；2026-12-18 生产上 49 个 scope 的 52 行 batch 与 11 行 head 以该方式修复，推荐预计算恢复。

完整当次操作与证据见[生产切换记录](../../docs/da2-production-cutover-20261218.md)。

## 历史读取与增量续写

12 月 14 日已完成一次性导入。正常部署和重启只使用 PG，不重新读取旧文件。首批导入记录见 ac51111。按以下顺序处理历史相关故障。

1. 在固定运行批次用 DA2-HISTORY-EVIDENCE.zip 内 state.sql 只读核对。首批 1500 个来源含 23:00:11 之前已续写的 1 个，按 1499 个来源报告时应排除该例。每天新增的成绩不改变原始名单。检查 score.history_recovery 的 files、gaps、matches_current，后者仅比较迁移时当前值。匿名明细与身份对照密钥保存在主机受限目录 /root/da2-history-1214，禁止公开对照文件。
2. score.history_snapshot 记录最初全量及可确认增量。通过源、序号和谱面定位，时间按上海时区处理。完整快照清空旧谱面集合，增量按歌曲与难度覆盖，再执行删除。源标识不可寻址、未来记录和无基线分别隔离。只用已确认的成绩来源，不拿文件时间当游玩时间。
3. 业务读服务在共享租约内把 PG 快照与后续 PG 变更合并，按原文件名去重。匹配基线摘要、完整读回和同源标记同时成立才略过过渡备份。永久替换或删除使用墓碑，禁止修改旧档案。普通读请求不追溯旧提交链。score.business_revision 和 score.business_head 供已有推荐与练习游标继续使用，诊断进度时不可直接比较 score.head 的局部序号。
4. 本批次已按顺序应用 production/history.sql 与 production/history_cursor.sql。仅在恢复缺失的独立数据库时从受保护备份恢复上述表、策略和视图。production/recover_history.py 是离线导入工具，绑定独立 PG socket 及 taiko-pg 对等身份，按 --run、--as-of、--root、--key 确定范围。默认仅预览，--apply 对每个来源做摘要验证和单独提交，拒绝覆盖不同的回执。history_cursor.py 仅提取可验证的旧进度，不参与历史准入。不得挂到服务启动路径。
5. 通过上方正式发布命令更新已核验的 PG 制品。检查 taiko-da2-read、taiko-da2-compute、taiko-da2@worker、taiko-da2-practice 的 score-reader.conf 和 Bot 使用同一制品。对变更来源在隔离的正式 Bot 身份下运行 production/verify_history.py，位置参数是按分区键排序的起止序号。只针对发生变更的来源读回，不重跑全批次。核对 Bot 日志同一追踪号的 incoming、matched、sent，以及成绩写入与两个 Outbox。无正式来信时只做隔离请求，禁止主动向测试群发送消息。

## Bot 消息与国服同步

发布目录使用清单中的版本和摘要前十位。解包摘要由 publish.py 核对。保留原始制品和系统凭据 taiko-qq、taiko-wahlap，恢复时还需恢复加密凭据对应的主机密钥及 PG 备份。不能用旧 .env.prod 启动服务。QQ 图片由 /var/cache/taiko-da2-qq 发布，公开 URL 前缀不变。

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
for path in / /my /forum /api/forum/home /api/account/auth/me /account/profile /account/songs /annual; do
  curl --noproxy '*' --max-time 15 -sS -o /dev/null -w "$path %{http_code} %{remote_ip} tls=%{ssl_verify_result}\n" "https://viewer.sakura-bot.cn$path"
done
for action in manual songs/create songs/update songs/import songs/delete bindings/current; do
  curl --noproxy '*' --max-time 15 -sS -o /dev/null -w "$action %{http_code}\n" \
    -H 'Origin: https://viewer.sakura-bot.cn' -H 'Content-Type: application/json' --data '{}' \
    "https://viewer.sakura-bot.cn/api/account/$action"
done
journalctl -u taiko-da2-https.service --since '15 minutes ago' -o cat
systemctl list-timers 'taiko-da2-*'
systemctl show taiko-da2-{catalog,https,practice,watch,backup}.service -p Id -p Result
```

首页、个人页、论坛、论坛 API、会话状态预期 200。旧年度报告 410。未携带会话的手动操作、成绩写入及切换请求预期 401。如出现 Nginx 403，应核对站点规则。内部路由保持隔离。匿名成绩、工单、审核类 API 应拒绝。Miku 登录续期的无效 JSON 对象预期 400，旧成绩令牌入口仍拒绝。

- https.timer 每分钟经公网域名验证 TLS 和页面。失败写入 journal。watch.timer 检查 PG，backup.timer 执行本机备份。没有接入新的对外告警渠道。
- watch 记录首次采样的 `idle_tx`。对正常事务，间隔 100 毫秒复查同一后台进程的状态变更时间，仍停在原处计入 `idle_tx_confirmed` 并报警。事务异常中止、锁等待、长事务按首次采样直接报警。日志只保留计数。
- Bot 通过 PG 通知及轮询预计算。TAIKO_R21_STATE 只用作既有材料定位键，ProtectHome 保持开启。Bot 的独立 Python 环境为 /opt/taiko-da2/bot-env。冷计算占用 PG 锁时，只有 taiko_bot 在 taiko_da2 的事务空闲时限为 120 秒。
- practice.timer 每两分钟复核已有游标和更新的成绩头。多绑定、源不匹配、无完整头均不自动结算。检查 practice 的 synchronized、unconfirmed、deferred。不得代用户确认绑定、消费或发送消息。
- catalog.timer 按上海时间 06:30 运行。独立进程分别采集 OurTaiko 等公开资料和 Wahlap 官方歌曲、称号。隔离 Worker 使用 PG 一致发布。国服状态仅取自 Wahlap。官方数据失效时核对最近成功时间和拒收原因，保留已发布状态。核对现有歌曲的修订、本地修正、旧 ID、定数、别名和 UGC 引用。
- 仅对 PG 新定数行中缺少结果的谱面执行 random_increment.py。固定模拟模型在 /opt/taiko-da2/random-model，来自已验收实验的 experiment_core.py、run_experiment.py 及 inputs/runtime。活动结果以 PG 为准。规则改变时按受影响键另行发布，禁止清空已有结果或整批重算。补算成功才通知 Viewer 载入，无法确认的行继续排除。

## 局部处置

先核对故障组件与依赖。必要时单独重启对应实例。Viewer 启动自检失败时发布程序恢复上一份 PG 配置。手动回退须选与现有数据库格式兼容的已验收制品和清单，重走发布流程，复查实际脚本地址、静态目录、首页动态及账号写入路由。保留已经提交的业务结果。同步响应中断时先按原请求号查回执。

若发现自动任务错误，仅停对应的 taiko-da2-practice.timer 或 taiko-da2-catalog.timer，检查正在运行的同名 service 及事务结果。处理部署问题不得回退到旧数据源、清空队列或使用历史 final_runtime.py stop 收回全体登录权。冷启动入口为 taiko-da2-internal.target 与 taiko-da2-www.socket。系统重启后逐实例检查活性、只读挂载、定时任务及实际 HTTPS。未经独立授权不启用外部操作，不处置历史数据。
