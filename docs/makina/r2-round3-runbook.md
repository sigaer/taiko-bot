# MY MAKINA R2 候选发布操作手册

仅供 Owner 授权后的正式窗口使用。本轮没有更新生产发布清单、安装程序、修改运行配置、执行生产迁移或向 QQ 发送测试内容。使用本手册时以获批的完整 Git 提交为准。

## 发布范围

建议下一正式版本为 **0.52.0**，基于 0.51.1 增加兼容的玩家功能。本轮保留源版本与线上清单，实验包的 `99.0.x` 版本和摘要不能用于生产。实际发布前若主线前进，复核变更、迁移起点及回退基线，重新做制品和回退演练。

- 玩家现在可以只练自己的曲目。新增量可获得基础成长、羁绊、成就、回忆及信件。只有原目标过线才有相应奖励。修复缺页后误算、重复消费、长距离目标占据首页等问题。详见[正式规则](r2-round3-contract.md)及[全部命令](r2-commands.md)。
- R2.0～R2.5 包括动态主页、练习建议与出勤清单、共同经历、周信月报和回信、羁绊故事与个人回忆、成长礼物、衣橱与常驻主题、季度纪念及周年分享。普通推荐算法默认行为、EXP 曲线、周上限、五季定价保持原口径。
- 只发布 Bot 和对应的管理脚本。无需重建业务库、上传曲库、搬动历史、切换代理或同步 Viewer。线上现行服务由 `taiko-da2@bot.service` 加载已核验的制品，使用本机 PostgreSQL 16。以[生产运行手册](../../maintenance/da2/FINAL_PRODUCTION_RUNBOOK.md)的 DA2 实际单元为准。

## 版本变更清单

| 阶段 | 给玩家带来的变化 |
|---|---|
| R2.0 | 自选曲也能积累基础成长。主页优先推荐近期有把握的下一步，可主动查看远期挑战。周计划分开说明名额、目标和加成。 |
| R2.1 | 按可信练习累积羁绊。新增故事、称呼和成长礼物。 |
| R2.2 | 在共同经历里看事实，在个人回忆中保存有代表性的一局。支持收藏、取消和匿名分享预览。 |
| R2.3 | 周信、月报和出勤清单串起练习。能从信里或自选记录带一首歌去下次出勤。 |
| R2.4 | 衣橱可试穿、兑换、搭配与卸下。支持收藏目标，过季商品保留在档案商店。 |
| R2.5 | 每 12 周一章。按实际记录生成季度回顾、周年信、成长对照和可关闭的练习习惯提示。 |

### 供审核的玩家公告草稿

发布前将日期与最终启用周核对。下文仅供审阅，本次未发送。

> **MY MAKINA R2 · 下次想练哪首，由你来选**
>
> 从上海时间 2027 年 1 月 4 日起，练自己喜欢的谱面，也能和真希奈一起成长。
>
> 先同步自己的成绩，发 `makina` 记下起点。下次出勤后，国服发 `taikoupdate`，Hiroba 发 `更新hiroba`，再发 `makina 结算`。能确认新练习发生在哪一周，没刷新最佳也能积累基础成长。时间不够明确时，有依据的进步仍会留下记录。Hiroba 建议在练习前后各更新一次。
>
> 想把一首歌留到下次？在 `makina 自主练习` 或 `makina 回信` 里选它，出勤前看看 `makina 清单` 就好。
>
> 每周最多 12 张不同谱面计入基础成长。同谱反复练，有新的突破仍能留下记录。想挑战普通达成或金合格，再从 `推荐歌曲` 选一项目标。加入清单不会自动签发目标。
>
> 原来的经验、星砂和已获得的物品都保留。过季也能在档案商店兑换。发 `makina 更多` 查看故事、个人回忆、装扮和回顾。分享前记得看预览，群里的预览也会被其他人看到。

[玩家命令速查](r2-commands.md) · [可信证据及奖励范围](r2-round3-contract.md) · [逐项验证](../../reports/makina/r2-round3-matrix.md)

## 配置与依赖

| 项目 | 本轮约定及缺失时的处理 |
|---|---|
| 运行身份 | Center 在 `TAIKO_MAKINA_STATE` 非空时注册命令，实际响应还须启用 `taiko`。处理个人指令时校验目录必须是绝对路径。公开帮助不依赖数据库和绑定。正式 [bot-business.conf](../../maintenance/da2/production/bot-business.conf) 用 `/nonexistent/da2/makina` 作逻辑名。未配置时不启用此入口。 |
| 授权与数据库 | 保留 `TAIKO_DA2_RUN_ID` 和已经批准的角色与批次。正式模式由 PG 接管账本、规则、回执及成绩，不能通过撤去批次变量切到本地 SQLite。SQLite 仅供离线验证。保留 `TAIKO_R21_STATE`、已有用户目录与曲库路径。 |
| 规则 | 使用已有 PG 内 5 份 v1 原始规则，校验与主线一致。不要更新原种子、删旧商品或把历史周套用新表。新日历使用 [release_calendar.STARTS](../../taiko_bot/makina/release_calendar.py)，默认上海时间 2027-01-04 00:00。 |
| 资源 | 使用已核验 Python 运行时、命令路由、太鼓解析依赖、中文字体、原图和代码内主题。检查 [安装包核验](../../tests/da2/r2c_artifact.py) 的文件归属、可读性、13 个导入和真实 PNG。无须新服务、额外凭据或外部画师交付。 |
| 常驻资源 | Bot 登录预算仍为 16 条 PG 连接，常驻进程预留 3 条空闲连接。每个事件循环至多同时处理 3 个真希奈请求，含等待最多 16 个，申请等待上限 10 秒。复用既有绘图执行器的两个线程。均按现有代码和服务角色启用，不新增环境变量或常驻进程。 |
| 发布工具 | 检查 `flock`、`rsync`、`runuser`、已安装的 Node、Chromium、TJA 运行文件、Viewer 的三份渲染脚本及 Playwright 依赖和七份公共资源包。沿用[原安装步骤](../../maintenance/da2/production/install-catalog.sh)，正式执行会同步管理工具并核对或补齐公共归档元数据。无需重制曲库或发布 Viewer。 |
| 消息 | 复用 QQ 官方 Bot 和 OneBot 通道。核对套接字、已配置私密文件的存在和权限，日志中不打印其值。可选的 `taiko-da2-makina.service` 是独立目录客户端，先记录原状态。 |

如需替换画稿，按 [art.MANIFEST](../../taiko_bot/makina/presentation/art.py) 将正式文件置于 `taiko_bot/makina/presentation/assets/wardrobe/`，背景为 1040×520，左侧 690 像素留给文字，立绘 `portrait.<表情>.<服装>.png` 为 640×1040 透明同姿势图，空槽用 `base`。第一份文件入库时，同一次变更在 `pyproject.toml` 的 `taiko_bot.makina.presentation` 声明中加入 `assets/wardrobe/*.png`。构建器要求声明必须命中实际文件。重建后核对 RECORD 与手机宽度渲染。当前仅随包提供原始真希奈，缺位由本地程序绘制的服装、表情和主题补齐。

## 批准前与窗口内的顺序

1. **冻结版本和生效周**。首次上线必须早于候选起点。若已到该周或预计赶不上，首次生效前，运行代码只需把 `release_calendar.STARTS` 改成未来周一。同步修改[玩家速查](r2-commands.md)、[规则说明](r2-round3-contract.md)和公告，按新日历校对使用固定日期的测试输入和预期，尤其是[首次章节起止周](../../tests/makina/test_r2b_chapters.py)。保留旧日历的审查记录。重跑命令、跨周、羁绊、五季、章节、升级及构建验证，记录新制品与批准日期。生效后固定原起点，后续新规则另定日期。任何时候都不要顺延已发布的 2026-12-21 目标奖励表。
2. **准备两套程序**。在全新暂存目录按[构建验收](../../reports/makina/r2-round3-packaging.md)从审核过的代码生成正式包，核对版本、内容摘要、迁移文件和只读启动。首次使用 `r2c_artifact.py --first-rollout`，后续恢复不带此参数。同步准备[受保护的回退程序](../../reports/makina/r2-round3-database.md#旧版反例与临时保护包)，保留生成器依赖的固定提交。两份清单分别绑定各自整树摘要，预先验证可重现。不要直接复制实验目录到生产。
3. **记录和备份**。授权运维在窗口前核实实例、程序、运行批次、版本、队列、可用空间、现有全备及连续 WAL，记录时间和 LSN。遵循[单机备份手册](../../maintenance/da2/PG_PRODUCTION_READINESS.md)。需要一份已验证且可恢复的完整基备和连续归档。仅有 dry-run 成功不足以证明能恢复。无需常驻副本。窗口内保留 WAL，暂停备份定时器，等待已开始的备份完成，记录原状态。
4. **预检和停写**。按[精确命令](../../reports/makina/r2-round3-database.md#正式运行步骤)核对制品和执行 `check_growth_release --dry-run`，首次应为 5→5、目标 11。记录服务状态，排空增长写入和在途消息，停止练习计时器及持有增长域权限的 Bot、worker、timer。同时暂停写入成绩的 sync，它没有增长域权限。保持 PostgreSQL 可用。核对无其他升级、未完事务、备份验证或写入。版本、权限、RLS、校验和、系统标识或批次有偏差立即停止。
5. **一次提交增长迁移**。同一受控会话以候选工具运行 `check_growth_release --apply`，按 006 访问记录、007 互动权益、008 发送意图、009 可重建进度及索引、010 限制批次权限、011 更正索引的顺序升级。重复 dry-run 应为 11→11。不要手工改迁移历史、切角色绕过检查或逐条粘贴 DDL。
6. **冷切换与核验**。数据库提交且版本复核通过后，使用本次正式清单及其已核验安装目录，调用 [Bot 冷启动入口](../../scripts/deploy_taiko.sh)。从已获批发布目录执行以下命令。下列 `INSTALLED_BOT` 为前述制品核验返回的已安装 `bot` 目录。入口会复制发布工具、更新单元并启动真实服务，仅允许授权操作员在正式窗口使用。

窗口中为每次切换新开受控 Bash 会话。`APPROVED_RELEASE_DIR` 指向纳入审核的发布目录。按独立审批记录设置 `APPROVED_BOT_VERSION`、`APPROVED_BOT_SHA256`（完整 64 位小写）、`INSTALLED_BOT`（以 `/bot` 结尾的规范绝对路径）。不能从待验清单、目录名或待验程序自行取值充当审批。线上登记实际首次生效的摘要与日历，保留到恢复验证完毕。

| `APPROVED_BOT_PHASE` | 操作条件 |
|---|---|
| `first` | 尚未首次启用。上海时间必须早于起点，安装前、启动前及各写入者启动时重新检查。若窗口过近，提前把起点整体顺延。 |
| `rollback` | 仅限 v11 受保护回退。另设 `APPROVED_ROLLBACK_STATEMENT` 为已核验且仅发布账号可读的 `makina-rollback.json` 规范绝对路径。其摘要固定到本轮演练。原主线和早期保护程序即使同为 0.51.1 也会拒绝。 |
| `resume` | 恢复已经启用过的候选。核对原登记的同一整包、起点及 v11 状态，不得用此选项跳过首次日期检查。 |

```bash
set -euo pipefail
cd "${APPROVED_RELEASE_DIR:?}"
: "${APPROVED_BOT_PHASE:?}" "${APPROVED_BOT_VERSION:?}" "${APPROVED_BOT_SHA256:?}" "${INSTALLED_BOT:?}"
export APPROVED_BOT_PHASE APPROVED_BOT_VERSION APPROVED_BOT_SHA256 INSTALLED_BOT
case "$APPROVED_BOT_PHASE" in
  first|resume) test -z "${APPROVED_ROLLBACK_STATEMENT+x}" ;;
  rollback) : "${APPROVED_ROLLBACK_STATEMENT:?}"; export APPROVED_ROLLBACK_STATEMENT ;;
  *) exit 64 ;;
esac
TAIKO_DA2_COLD=1 scripts/deploy_taiko.sh "$APPROVED_BOT_VERSION" 0
check_makina_units() {
  local unit pid
  for unit in taiko-da2-pg.service taiko-da2-{read,compute,account}.socket
  do
    systemctl is-active "$unit" || return 1
  done
  for unit in taiko-da2@{bot,worker,timer,sync}.service taiko-da2-{read,compute,account}.service
  do
    systemctl is-active "$unit" || return 1
    pid=$(systemctl show "$unit" --property=MainPID --value) || return 1
    test "$pid" -gt 1 || return 1
    test "/proc/$pid/root/opt/taiko-da2/runtime/bot" -ef "$INSTALLED_BOT" || return 1
    printf '%s\n' "$unit"
    systemctl show "$unit" --property=MainPID,ActiveEnterTimestamp,Result,NRestarts || return 1
    test "$pid" = "$(systemctl show "$unit" --property=MainPID --value)" || return 1
  done
}
check_makina_units
systemctl list-timers taiko-da2-practice.timer taiko-da2-backup.timer taiko-da2-watch.timer
```

7. **放行**。逐个检查 7 个常驻进程、3 个套接字及数据库。核对新进程启动时间、实际挂载路径、版本和摘要。在本地只读验证后再次运行 `check_makina_units`，比对 PID、启动时间与 `NRestarts`，异常重启、非成功结果或缺项时暂停放行并查明原因。核对消息通道、公开查询、原先在用的目录客户端和练习任务，恢复备份计时器的原状态。检查角色、连接及只读健康汇总，再执行本手册中放行当日的实机检查。日期或证据不足的场景标为待核。首个有效账号访问可能重建轻量进度，后续只处理新增事实。新绑定只建起点，重复打开不能产生第二份奖励。无需全服预热、批量补分或统一发信。

完成后退出该审批会话。后续同代例行热更新不带上述变量，核实当前服务进程、挂载内的日历和目标程序的日历相同。读取失败、进程变化或旧应用没有日历时不得热切换。不要经热更新从旧主线上线或回退。

## 出错时的决策

| 观察 | 操作 |
|---|---|
| 升级前校验失败或遇锁超时 | 保持写入暂停，查批次、连接、迁移 SHA、权限、锁和归档。确认事务已撤销，运行态仍为 5 时方可恢复原程序。不得强杀业务会话或修饰版本号。 |
| DDL 已提交，应用切换未完成 | 保留版本 11。先核实程序完整性与实际运行单元。安装中断可能已有部分服务启动。先核对进程、定时器、在途请求和已提交写入，再次停写并检查版本。首次窗口跨过周一起点，确未启用则保持暂停并整体顺延后重审。若已有新规则生效或已发权益，冻结原日历，核验后按恢复处理。其他中断修复原因后使用同一批准制品和阶段重试。即使文件完全相同也应启动新进程。按先前记录恢复目录客户端。 |
| 需要退回旧应用 | 排空增长写入，复核版本 11。按[回退演练](../../reports/makina/r2-round3-database.md)的受保护清单和**本次候选的发布工具**冷启动旧应用。禁止直接运行未加保护的 0.51.1、旧升级器、降表或重置运行版本。维护期间暂缓真希奈结算和消费，保留成绩、推荐凭证与在途请求。 |
| 恢复候选 | 再次停写与确认 11，使用原候选制品冷启动。已生效后不再检查日历是否仍在未来。核对维护期 Publication、推荐签收、目标奖励、周基础、羁绊、库存、收藏及送达回执。无法证实时仅保留有凭据的部分。 |
| 确认数据损坏 | 停止受影响写入，保全现场与后续 WAL，按备份手册在隔离环境还原到核定时间或 LSN。核对批次和前后资产，再由授权负责人决定切换与增量对账。不可为了回退代码覆盖玩家的新资产。 |

### 连接或回执异常

- 观察临时错误类别、排队时间、归还连接数和 [回执恢复状态](../../reports/makina/r2-round3-reliability.md)。账号换绑或撤权后不代为恢复旧绑定的个人页。不得因网络超时重放扣款、奖励或群消息。
- PG 重启会使旧连接失效。待原数据库可用后，用已授权测试账号做只读复核。清理失效连接时仍可能出现临时失败。若持续失败，查实际服务、批次、连接池和认证，再按既有流程冷启动受影响进程。不得通过移除权限校验、扩大角色或切到本地数据库恢复。
- 同一请求被多端重投、慢发送、撤权及内存的实测见[连接与资源报告](../../reports/makina/r2-round3-resources.md)。不要把一次确认回执当作已经阅读。

## 最小实机验收

本轮使用模拟传输、真实适配器代码及隔离数据库。以下检查只能在正式放行后，由授权人员在批准的测试账号与测试会话内完成。不要在玩家群、真实玩家账号或公开会话试发。

**放行当日**

- [ ] QQ 私聊与批准的测试群各打开一次主页。群内提及机器人自己可响应，提及他人或全体要静默。没有提及任何人时，以适配器接收范围为准。核对收件人、消息顺序和按钮。OneBot 用同一条文字命令对照，检查无键盘时编号与操作仍可用。
- [ ] 核对授权、已有权益与历史起点。只读重开和一次可撤销的试穿不能改变可用星砂。用本轮带上下文的交互按钮测试切号，旧选择不得误改任一账号。早期无标记按钮等同手输，对当前账号生效，不能用来试切号后清空清单。
- [ ] 在实际气泡中检查主页、长曲名、已有回忆、字体和对比度。自然遇到图片故障时查看文字及按钮，不主动破坏图片服务。早于新规则起点时，自主练习尚未开放。

**生效并有可核实的新游玩后**

- [ ] 使用已批准同步的测试账号，核对自主游玩的新增、重复结算与重开。核对同谱追加推荐成绩后没有重复消耗名额。自然遇到弱网、重投或撤权时，对照请求、回执和账本，不应重复扣款或产生错误记录。无需强制断网、断库或修改凭证。
- [ ] 有可分享内容时，在私聊打开分享预览，先取消，再开新预览。核对确认按钮参数完整、只指向这份预览且不能跨聊天使用。在明确批准的测试会话内确认一次，检查正文、图片、缩略图都不带游戏名、自定义称呼、账号或头像。平台发言者仍可见，曲名、分数和日期可能被认识的人认出。

**首个完整上海练习周结束后**

- [ ] 检查周信的手机可读性和练习归属。点周信第一首加入清单，返回重开并确认身份与曲目。重复点击不能多一份。只改清单不发目标。空周、没有适合加入的曲目、没有可分享内容时，对应操作保留待核状态。有内容后再验。

**任意时点**

- [ ] 任一串号、错误对象、重复奖励、公开私密字段或错误扣款立即停用相应入口并保全脱敏证据，按上表处理。对已经提交网络的消息不承诺撤回。

## 观察与复盘

操作仅用获批的本机只读连接。沿用运维手册的会话配置，给定已验证批次 `TAIKO_DA2_RUN_ID` 和待查上海周一零时的 Unix 秒数 `WEEK_START`。禁止把凭据放进命令、截图和报告。`growth_status.sql` 按账号和周检查不同谱面、名额、成长、羁绊、基础经验和星砂、目标奖励及周加成。四种周加成合计的 EXP 和星砂分别不得超过 35。先核对输出的 `schema_version=11`、`status=verified` 及 `shanghai_monday` 对应的上海日期。填成 UTC 零点、毫秒或找不到运行分区时，脚本在统计前报错。不可把错误、无输出或错选周解读为零异常。脚本有读锁与语句超时，复盘只在非高峰手动执行。

```bash
set -euo pipefail
cd "${APPROVED_RELEASE_DIR:?}"
read -r today weekday < <(TZ=Asia/Shanghai date '+%F %u')
monday=$(TZ=Asia/Shanghai date -d "$today $((weekday-1)) days ago" +%F)
WEEK_START=$(TZ=Asia/Shanghai date -d "$monday 00:00:00" +%s)
printf 'Shanghai Monday %s (%s)\n' "$monday" "$WEEK_START"
runuser -u taiko-pg -- env -i PATH=/usr/bin:/bin /opt/taiko-pg/16.16/bin/psql -Xw \
  -h /run/taiko-da2-pg -p 55432 -U taiko_db_admin -d taiko_da2 -v ON_ERROR_STOP=1 \
  -v run="${TAIKO_DA2_RUN_ID:?}" -v week="${WEEK_START:?}" -f - < maintenance/da2/growth_status.sql
```

下面的复盘只在低峰另行执行。`COHORT_MONDAY` 取连续采集后的完整上海周一日期，格式为 `YYYY-MM-DD`。基准周未结束时不要计算。

```bash
set -euo pipefail
cd "${APPROVED_RELEASE_DIR:?}"
WEEK_START=$(TZ=Asia/Shanghai date -d "${COHORT_MONDAY:?} 00:00:00" +%s)
test "$(TZ=Asia/Shanghai date -d "@$WEEK_START" +%F-%u)" = "$COHORT_MONDAY-1"
test "$((WEEK_START + 604800))" -le "$(date +%s)"
runuser -u taiko-pg -- env -i PATH=/usr/bin:/bin /opt/taiko-pg/16.16/bin/psql -Xw \
  -h /run/taiko-da2-pg -p 55432 -U taiko_db_admin -d taiko_da2 -v ON_ERROR_STOP=1 \
  -v run="${TAIKO_DA2_RUN_ID:?}" -v week="${WEEK_START:?}" -f - < maintenance/da2/growth_followup.sql
```

| 时间 | 看什么 | 何时介入 |
|---|---|---|
| 启动当下 | 分区 11 / verified，批次、连接、加载目录、真实发送与媒体通道，备份和定时器 | 启动循环、工具校验失败、运行分区不一致或上限检查非零时暂停相关写入。 |
| 前几小时与次日 | 按来源、页型区分预热和首访。观察授权失败、结算耗时 P50/P95、文字回退、未知送达、回执积压、连接等待与 WAL | 持续上升先看错误类型与上次成功时间。排查上游采集、图片发布、数据库和绑定授权，禁止将未知回执直接标为成功。 |
| 首个周一与每次季切 | 同谱周名额与已核实张数、档位与超额、已达成目标、羁绊上限、旧季可兑换、历史资产和主题编号 | 日期偏移、逻辑周不一致、上限异常或原权益不可见时先查批次、日历和更正链，禁止重算已结清周。 |

[回访脚本](../../maintenance/da2/growth_followup.sql)按游戏账号和批次分别给出已结束基准周的人数、第 1 周和第 4 周的回访人数。两组各自取基准周账号集合与观察周集合的交集。相邻周来过多次只算一次，跨平台同账号不重复。

- 只选从连续采集开始后的第一个完整上海自然周及以后的基准周。脚本只校验日历边界，不知道启用时间。若数据采集中断，避开受影响的基准周和观察周。
- `delivered` 使用 `kind=visit` 且请求键非空的确认送达，排除被动谱单、无请求标识和未确认的发送。只说明消息成功送达，不能证明已经阅读。
- `practiced` 使用可归周且未被后续证据撤销的真实练习。包含超额、自主练习和推荐练习，排除没有明确奖励周的区间。合并观察只按可证明的周计入。
- 回访比例为对应回访人数除以该行基准人数。不完整周显示空值。没有基准样本或周起点不合法时没有对应行。不要填零。第 4 周是基准周后第 4 个自然周，不能解读为每天连续回来。两个指标均无用户明细输出。
- 建议在观察周完整结束后加一个同步宽限期，再按相同口径复查，单列迟到数据、更正、版本切换、节假日和平台故障。仅在样本足够时比较上线前后、练习频率与来源分布，避免公开小组详情。尚未有自主练习记录的老版本缺少可比分母。无目标达成不代表从未使用推荐，不能据此给人贴标签。
- [合成数据回归](../../tests/da2/test_makina_r2c_followup.py)验证了重复使用、撤销、未知周、未结束周、其他运行批次和部分确认的独立计数。合成账号无法证明真实留存变化。
