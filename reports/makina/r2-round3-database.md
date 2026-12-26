# MY MAKINA R2 第三轮数据库验收与操作手册

## 发布判断

已在一次性 PostgreSQL 16.16 和离线 SQLite 上验证主线、候选、旧应用、再恢复候选的实际业务链路。**线上回退须用本文验证过的保护包，保留增长库 v10**。原样退到旧程序会在一类重复成绩上误发奖励。旧安装器也会拒绝 v10。保护包未准备好或摘要不符时，应保持增长写入关闭，排障后向前恢复。

本轮没有执行生产升级、回退、发布或发送消息。业务数据、口令与授权样例全部合成。服务器标志位、旧程序摘要及主代理提供的生产 schema 元数据只作只读核对。正式部署的时间、停写和真实包验签仍须在 Owner 批准的发布窗口完成。

## 起点与迁移

- 本轮开始时 `origin/main` 为 `7aa8c76a33b20995c3b304ce87889216bb20e83f`。第二轮交接为 `75a11b2e8a744ae8d4747c679b8f0b3a68f9d6e7`。正式旧程序 0.51.1 的整目录摘要与该 main 中 [release.json](../../maintenance/da2/production/release.json) 固定的值一致。
- 主代理只读核对生产 PostgreSQL 16.16 的 `growth.schema_history`，版本 1～5 的摘要与 main 完全一致。运行分区版本仅 5。生产策略元数据中 `pinned_run` 有 156 条，`practice_source` 4 条，`addressable_source` 1 条。增长域现有 37 张受保护表逐名纳入前置校验。未读取玩家记录。
- [旧的全域校验](../../maintenance/da2/wave3_verify.py) 中的固定总数属于早期初始化流程。当前 [Bot 发布入口](../../scripts/deploy_taiko.sh) 调用 [publish.py](../../maintenance/da2/production/publish.py)。本次不改全域校验、不重放初始化脚本，按增长域确切表名、角色、表达式复核，其他域的策略名称和数量保持不变。
- 1 为 `foundation.sql` 将 `@` 换成 `growth` 后的内容，2 为 `growth.sql`。3～10 按文件号连续执行。沿用 [db.py](../../da2/db.py) 的历史摘要和同一事务，不更改任何已发布 SQL。

| 版本 | 已核用途 | SHA-256 |
| --- | --- | --- |
| 1 | 域基础、迁移和分区 | `63c63b3db56f587c76da28d929b8ff3f32663ad29e9729497dd490b2ff7f6bb1` |
| 2 | 主线增长账本 | `0ea147c74b73c9641ceb30380b38f4105b50ff32a8684dd85bad7cb16a007c9e` |
| 3 | 主线历史迁移 | `e379dbb54ad5e3a87c99304db19177e1b2b8c74e73becba1b7e6f848c5694367` |
| 4 | 主线历史迁移 | `9da6b2f6ae28cc1212eafcf4910d1cd2865e7779227f56857eecff38d4bd9e02` |
| 5 | 主线运行版本 | `91335b6074a8352b33f20bdefb81c6e9b51e973f957d6827a60ae9323400bb67` |
| [6](../../da2/sql/growth_006.sql) | 第一轮目标提示、送达记录与事件、序列、7 条索引 | `dea618924a75f8417df9c030116c488904aa0dd0e8d732bfec610080e00ee364` |
| [7](../../da2/sql/growth_007.sql) | 设置、穿戴、回忆、清单、回顾和 3 条索引 | `af7450a407417f8d8bf3cb94ce49a468d496623a3caa9b0b70200c305873b121` |
| [8](../../da2/sql/growth_008.sql) | 发送意图与未知结果 | `4b6f87c7ed6f4fac2453a4500bfe8d6388824b4736dd4f022efcfc2e8d475efe` |
| [9](../../da2/sql/growth_009.sql) | 可重建进度、2 条练习索引和 2 条请求去重查询索引 | `d88f6c82de60ad5089104e22000c55238af97472b7e08aeeac83b50e3f370639` |
| [10](../../da2/sql/growth_010.sql) | 10 张新增表补齐限制性登录批次策略 | `1f0a1bbb4951cf70384aea819cab590fea0d2005f81ad80b9bc6059f45963cc2` |

### 为什么需要第 10 版

[run_scope.sql](../../maintenance/da2/production/run_scope.sql) 只在配置时处理当时已有的表。若直接在 v5 上执行 6～9，新增表只受 `current_setting('taiko.run_id')` 约束。演练中从 v5 升至 v8 的恢复副本确认新增表缺少登录批次限制。第 10 版对已配置环境逐表补 `pinned_run AS RESTRICTIVE`，读写均要求服务登录对应的 `da2_endpoint.authorized_run()`。新建空库沿用随后执行全域准入的顺序。策略和准入表仅存在一方时拒绝升级。普通建表沿用域 owner，仅创建上述限制策略期间回到管理身份，不向域 owner 增发访问端点的权限。

独立[增长升级程序](../../da2/ops/growth_upgrade.py) 检查原有 37 张表的登录限制与新增 10 张表的双重约束。逐项校验角色归属、授权、列授权、授权转发、序列、已验证约束和 14 条显式索引。在 PostgreSQL 16 的 `pg_catalog` 搜索路径下，对新增约束和显式索引的定义排序计算摘要，避免只查数量或名称。已核摘要为 `3b4f831affa7b7cb8b58bc53b6e848850fc7f3bf12c9c1ef13aad159c6469bf7`。如后续版本改变 DDL，须先在独立基线复核实际差异。

## 可复跑的整链路演练

在拥有上述两个本地 Git 对象的候选工作树根执行。需要 Linux 私有挂载和网络命名空间、PG16 工具、项目测试环境及独立的 root 临时目录。脚本不接受外部 DSN，不导入线上命令入口。首条命令使用未改动的真实 main 代码回退，其后两条分别是应当失败的旧程序负对照。请单独运行两条负对照。下节另执行有保护的完整回退。

```bash
export DA2_PG_BIN=/opt/taiko-pg/16.16/bin
QA_PYTHON=/var/tmp/makina-r2-venv/bin/python
"$QA_PYTHON" -IB tests/da2/r2c_upgrade.py
"$QA_PYTHON" -IB tests/da2/r2c_upgrade.py --probe-legacy
"$QA_PYTHON" -IB tests/da2/r2c_upgrade.py --probe-deletion
```

[驱动](../../tests/da2/r2c_upgrade.py) 通过 Git 导出 main，以不同进程加载每个版本。独立网络、挂载、HOME、配置与临时凭据，遮蔽生产路径、/run 和已发布程序目录。以非特权账号初始化私有集群，只监听临时 Unix socket。每个阶段核对命名空间、数据目录、系统标识、库名、集群名、套接字和本次代码来源。结束清理数据库、记录、转储、凭据及旧代码。仅在[实验入口](../../tests/da2/r2c_upgrade_stage.py) 将既有生产运行适配层指向临时端点，并将管理用户和维护标记替换为实验值。普通应用仍使用生产式登录、角色切换、池和 RLS。

- main 自己安装 v5、SLIM 和目录，执行正式分区准入、登录与来源策略，构造五个各有临时 SCRAM 口令的服务登录、两个完整运行批次、一个隔离分区批次和一个历史导入批次。
- 单机临时库 `pg_dump -Fc` 后在同一实验实例新建库并 `pg_restore --exit-on-error`。逐项对比 364 个表和序列的内容、owner、ACL 及序列位置。一次实测转储 1,161,758 字节，演练终点库 25,762,839 字节。恢复副本另测 5→8→10，随后删除。
- 主路径 5→10 一次事务只推进两个同版本且全分区已验证的 runtime，隔离与归档保留 v5。除 schema 历史、运行版本外，升级前全部内容保持不变。升级后 375 个关系，重复 apply 和只读复核均无变化，恢复候选时 `advanced=0`。
- 分别在 6、7、8、9、10 末尾注入事务错误，逐次回到原副本内容。错系统、错运行批次、缺 pin、越权角色、隔离分区、脚本断号、旧摘要差异均拒绝。持有应用运行表读锁时升级超时并撤销，不断开对方连接。
- 后置检查在事务提交前拒绝漏建索引。另以 12 个独立故障复核已装库，涵盖移除 pin、宽松 runtime、跨域表授权、送达记录删除、序列撤权与越权、列授权、转授权、缺约束、未验证约束、同名错误索引和同名恒真检查。每次故障随事务回滚。
- [权限验收](../../tests/da2/r2c_upgrade_policies.py) 实际以 Bot、worker、timer 登录测试增长读写。Viewer 和 sync 不能进入增长域。五种登录均不能切换成 owner 或 loader。同名玩家位于另一运行批次时，即使替换会话 run_id，三个允许登录对十张表的跨批次读取与插入各 30 次均被隔离。验证外键、唯一键、状态、回顾修订、位置约束和送达记录不可改写。池中连续成功与取消后无计算锁残留。
- SQLite 复用原离线升级机制，核对等价业务表与索引，执行 `integrity_check` 和 `foreign_key_check`。PostgreSQL 业务路径强制禁止落回本地 SQLite，两者使用互不共享的合成账号目录。

## 实际业务结果

[合成旅程](../../tests/da2/r2c_upgrade_journey.py) 通过正式绑定、成绩 Publication、推荐送达、授权、结算、商店和清单入口运行。旧账户按 18 个历史周使用原权益接口准备积蓄。对各阶段核对每一笔旧奖励、消费、物品和练习事件仍存在，以及 profile 与账本的合计、周名额及经济上限。下表中事件包括目标、游玩和永久事实。两库结果一致。

| 阶段 | 累计 EXP | 累计星砂 | 羁绊计入 | 星砂余额 | 奖励行 | 事件行 | 库存 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| main 旧号、目标与称号 | 1635 | 1365 | 36 | 1335 | 21 | 4 | 3 |
| 候选首次开通、自主练习、兑换 | 1645 | 1375 | 37 | 985 | 26 | 7 | 10 |
| 旧程序跨周结算 | 1680 | 1410 | 38 | 1020 | 36 | 20 | 10 |
| 再次升级、恢复补记 | 1720 | 1445 | 43 | 1055 | 49 | 30 | 11 |

1. 保留 23 号称号。候选只用真实送达的 3 号曲生成普通和重练目标，冻结有效期仅位于 spec 外层 `predictionUntil`。加入清单，自主练 5、7 号，收藏回忆，兑换并穿戴 303、305。
2. 旧程序实际打开主页、任务、商店、背包、羁绊及共同经历。已买旧商品仍识别，未知新商品拒绝报价、购买或装备，扣款不变。保留新版清单、回忆、商品和穿戴状态。3 号普通后升金，仅一次基础名额，两笔符合条件的目标奖励。
3. 旧程序期间第 9 首两次有效游玩，第 11 首无 PB。第二周仅自主 13、15、17。第三周推荐 10、12、14 各重练一次均无 PB。旧版正常结清后两周，冻结规则中没有新羁绊键。候选恢复识别已开通账号的授权起点，第一周恰有 3、5、7、9、11 五个名额。第二周补三张，第三周保留全部既有事件。仅补允许生效的缺失羁绊规则，后两周各计 2，其他已冻结内容逐项不变。
4. 原旧提交的当前头与已被替换的父记录均注入双行冲突。恢复后两首均无事件。重新结算两次没有新奖励。对个人回忆、周回顾、收藏和穿戴逐项核对。以完整事实深度审核派生进度，删除实验账号的派生结果并重建再核对。第二个玩家无法使用第一人的清单、回忆、装备或奖励。
5. 恢复补记依赖候选首次有效打开或签收后保留的绑定与 Publication 起点。旧版运行期间首次到访、此前没有可信起点的账号，只能在恢复后建立起点。超出可追溯证据的历史不猜测奖励周。旧代码不会展示候选新内容。

## 旧版反例与临时保护包

原样 main 回退可通过常规旅程。`da2.ops.production.validate` 的新连接核对运行版本和数据库实际最大历史版本，两者同为 10 时可正常读写。把运行版本单独改成 5 后确实拒绝。旧 `da2.db.install` 面对 v10 会报 `unexpected schema history`，回退期间严禁用它安装或降级。

`--probe-legacy` 单独在回退期间向已送达的 3 号目标加入重复分数行，游玩计数从 8 变成两个互相冲突的值，异常高分为 982000。原 PG 逻辑提前选定高分，旧结算写入 play、growth-pb、两条 goal，消耗名额并多给 20 EXP 和 20 星砂。断言如实失败，累计值由 1645 / 1375 变为 1665 / 1395。

`--probe-deletion` 在另一套临时库删除已有 8 次的 3 号成绩，再换成计数 1。原 main 在该恢复记录上写入 play 和 goal，误发 10 EXP 以及 10 星砂。保护包保留已核实的计数下限和中断位置，验证整行删除和直接重置两种路径。重现一次、恢复到旧计数、首次重新越过旧下限均不发奖，其后同谱的可信前后记录可以正常达成。

仅过滤本次奖励仍有问题。下一份完整成绩明确为 820000，旧版仍会用 982000 作为历史下限，挡住 910000 的真实进步。修复在提取观察时消除冲突行的计数值，保留既有可信计数下限，再等新的完整观察。原始提交保留可查。回退还须拒绝不完整提交替换正式当前头。使用真实 `slim.write_delta` 后，回退程序暂时停止该账号的 Makina 结算。完整提交恢复后继续。SQLite 的局部文档同样不得产生奖励。

[保护包生成器](../../maintenance/da2/makina_rollback.py) 固定原 main 与已测修复基准 `fa513ce997fba990e2dab9fba132f9ba62b91308`。从修复基准取 `da2/slim/{repository,score}.py`、`da2/runtime_score.py`，对 main 的 `native.py` 只带入当前头、谱面身份和原始冲突检查，带入候选 `evidence.py` 对局部数据、歧义计数、已删除成绩的保护，`continuous_evidence.py` 只更新首次游玩判定。没有候选命令、新商品、增长算法或新安装器。旧入口与依赖保持原包。生成的是整目录部署用的临时覆盖文件，不作为可安装 wheel 使用。

| 对象 | SHA-256 |
| --- | --- |
| 原程序 0.51.1 整树 | `8d829835cdc1edead370f939316cb78d6857881ea3d02553e23d26b54f5d63c0` |
| 六个公开修复文件的可重建 zip，101,746 字节 | `6567d826e7e39c58b93c828f9545b3a722d1c5b57eeeadb6eff3bc02d4e8ba41` |
| 包含前后文件摘要的 JSON | `83a8a58502d79b61263ad91f5d5a761a9f9141e5c2379e24439ca16322de754c` |
| 完整保护程序 0.51.1 整树 | `b340020fa7c812ed06eb9567c7141fed132d8c7f67f3d2967373d22b77be53a5` |

现场只保留 `/var/tmp/taiko-makina-r2c-rollback-fa513ce/overlay/makina-rollback.{zip,json}`，目录 0700，文件 0600。它们只供复核。正式回退应从 Owner 审核的源码和旧程序重新生成，核对上表，拒用来源不明的临时目录。若旧包、版本、依赖或提交改变，先重新审阅并完整复跑。以下命令只在独立暂存目录生成和验证，不更新任何发布配置。

```bash
set -euo pipefail
umask 077
work=$(mktemp -d /var/tmp/makina-rehearsal.XXXXXXXX)
old=/opt/taiko-da2/bot-0.51.1-8d829835cd/bot
python3 -IB maintenance/da2/makina_rollback.py --installed "$old" --output "$work/guarded" --stage
sha256sum "$work/guarded"/makina-rollback.{json,zip}
(cd "$work/guarded/bot" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum)
DA2_PG_BIN=/opt/taiko-pg/16.16/bin "$QA_PYTHON" -IB tests/da2/r2c_upgrade.py --guarded "$work/guarded"
```

驱动对 zip、元数据、修复文件和原样保留的应用文件分别注入改动，四种均被拒绝。只运行复制到隔离环境的已核验代码。保护包反例实测为两个库均零事件、零奖励，完整起点后 910000 普通达成、950000 升金，资产逐项与上表一致。生成前后原程序目录摘要相同。关闭演练后只清理自己新建的工作目录。旧程序及私有依赖不入库。临时包在候选恢复、核对通过并结束该次回退保障窗口后撤下。

## 性能补测

[收据读探针](../../tests/da2/r2c_upgrade_receipts.py) 在同一实验实例逐组生成每次发布一个完整头和一个历史增量的合成数据。每组测八次，第一轮预热，余七次取中位毫秒。每次核对原 main 与当前父收据结果完全一致。Hiroba 另核对同一历史原始对象和当时实时视图的两个有效摘要。组后回滚数据。以下仅测历史收据和对象归属，不含完整结算、网络或图片。

| 歌曲数 | 发布次数 | 父收据 main | 父收据候选 | 两个 Hiroba 摘要第二轮 | 两个摘要候选 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | 52 | 1.131 | 0.792 | 0.758 | 0.516 |
| 380 | 52 | 2.988 | 0.939 | 1.128 | 0.670 |
| 380 | 156 | 7.125 | 0.891 | 6.599 | 0.665 |
| 380 | 260 | 12.229 | 1.032 | 11.622 | 0.841 |
| 380 | 1825 | 73.106 | 1.143 | 68.721 | 0.862 |
| 1500 | 260 | 55.368 | 1.768 | 46.559 | 1.262 |

两条完整演练同时复跑时，主机争用显著。380 首、1,825 次的父收据中位值分别为 427.080→16.546 和 254.883→6.264 毫秒。Hiroba 的两份摘要分别为 235.028→4.277 和 250.205→3.856 毫秒。绝对耗时受并发负载影响，不能将单次样本当作稳定上限。

当前提交和最近父提交优先走主键。较老或结构不同的历史对象仍需原始归属校验。未记录检重证明的旧头额外读一次原始当前对象。所有权、跨提交、错误摘要、旧行冲突、取消和释放锁的其他反例见[共享回归](r2-round3-shared-tests.md)。

## 正式运行步骤

以下仅供授权窗口使用。遵循 [PG 单机备份手册](../../maintenance/da2/PG_PRODUCTION_READINESS.md) 与 [现行发布手册](../../maintenance/da2/FINAL_PRODUCTION_RUNBOOK.md)。本轮未执行下列生产动作。

### 1. 预检和备份

1. 记录当前程序和完整摘要，确认旧程序可重建、保护包通过上节演练，候选整包包含 `da2/ops/growth_upgrade.py`、完整 1～10 SQL 及所有候选运行资源。比对 Owner 批准的整树摘要。程序目录由受信发布账号持有，服务用户只读，目录与文件不得允许组或其他用户写入，不接受符号链接、未知文件及字节码。临时目录不能直接作为运行路径。
2. 核对 `taiko-da2-pg.service` 运行，保留 `/etc/taiko-da2/{maintenance,accepted-run.env,internal.env}`，确认没有 `/run/taiko-da2-edge.open`。既有标记是发布环境前置检查，不能代替停写。隔离演练之外只验证了 `taiko-pg` 对管理解释器和上述标记的路径可达性，未读取这些配置内容。
3. 保留现有已验证单份全备及连续 WAL，核对最近备份时间、归档与剩余空间。记录窗口开始时刻、LSN、运行批次、队列深度、版本和资产汇总。若备份过期、WAL 中断或验证失败，先按现行手册补齐并验证。仅在授权维护时执行主动复验或轮换。无需另建长期副本或异机。下例在受控 root 会话中使用既有环境，勿回显环境内容。

```bash
cd /
. /etc/taiko-da2/instance.env
. /etc/taiko-da2/accepted-run.env
unshare --net runuser -u taiko-pg -- env -i PATH=/opt/taiko-pg/16.16/bin:/usr/bin:/bin \
  /opt/taiko-da2/current/bin/python -IB -m da2.ops.local_backup --scope taiko-full \
  --system-id "$TAIKO_DA2_SYSTEM_ID" --verify --dry-run
systemctl list-timers taiko-da2-backup.timer taiko-da2-watch.timer
journalctl -u taiko-da2-backup.service -u taiko-da2-watch.service -n 30
```

### 2. 仅升级增长域

将 `RC_BOT` 指向批准候选程序的绝对包根，例如发布制品目录下的 `bot`。管理解释器须能访问此目录，核实所导入管理模块来自候选包。旧管理环境的同名模块不能用于此次迁移。下例通过脚本显式限定导入根，PG 端点固定为当前架构的本机 Unix socket，不接受 DSN。

```bash
check_growth_release() {
  unshare --net runuser -u taiko-pg -- env -i PATH=/usr/bin:/bin \
    /opt/taiko-da2/current/bin/python -IB -c '
import pathlib, runpy, sys
root = pathlib.Path(sys.argv.pop(1)).resolve(strict=True)
sys.path.insert(0, str(root))
import da2.ops
if pathlib.Path(da2.ops.__file__).resolve() != root / "da2/ops/__init__.py":
    raise SystemExit("unexpected management module")
runpy.run_module("da2.ops.growth_upgrade", run_name="__main__")
' "${RC_BOT:?}" --scope taiko-full --system-id "${TAIKO_DA2_SYSTEM_ID:?}" \
    --run-id "${TAIKO_DA2_RUN_ID:?}" "$1"
}
check_growth_release --dry-run
```

预检只读，起点应为 `before=after=5,target=10`。与审核基线不同先查清原因。核对五个服务登录、批次和实际运行角色，排空增长写入，暂停 `taiko-da2-practice.timer` 及使用增长域的 Bot、worker、timer。核实没有遗留任务或未结束事务。无需为这一步停掉 PG 或改授权。准备好候选和保护包后才在同一受控会话按顺序执行。

```bash
check_growth_release --apply
check_growth_release --dry-run
```

程序以 `taiko-pg` 本机管理身份确认 PG16、数据目录、系统标识、主库状态、角色和授权批次，持有现有迁移 advisory 事务锁及 `growth.migration_run` 排他锁。三秒获取锁失败即退出。迁移后同事务复核授权、RLS、约束、索引和全部批次版本，任一差异都会回滚。预期 `after=10,target=10`，实际推进数量应等于本机核实的完整运行批次数，不能套用实验的两个批次。任何超时或失联先用 dry-run 确认提交结果。

### 3. 启动、检查和回退

- 完整升级成功后，使用已审核的候选发布工作目录和其中 `release.json` 的同一版本，按当前冷模式入口 `TAIKO_DA2_COLD=1 scripts/deploy_taiko.sh "$bot" 0` 启动。验证服务、套接字、周期 timer、增长登录、投递回执、score / portfolio 队列、PG 锁及长事务。官方 QQ 和 OneBot 的实机验收由正式窗口另行安排。
- 升级未提交时，保持写入暂停，确认旧历史完整且 dry-run 仍为 5，按旧程序正常恢复。数据库已提交且需要应用回退时保留 v10、候选升级工具和所有新记录。排空增长写入，先复核 dry-run 仍为 10。保护包通过重新生成、逐文件、整包和目录权限核验后，才允许由授权发布人将其作为独立制品 `/opt/taiko-da2/bot-0.51.1-b340020fa7/bot`。在单独的、已审核的临时发布工作目录中仅将清单的 bot 项换为上方 JSON 的 `bot` 值，核对版本与摘要，按相同冷模式入口指定 0.51.1。保留原主线、候选及正式清单。不得原地覆盖旧安装、不执行旧安装器或 down SQL。
- 重新恢复候选前再次排空增长写入，用候选工具确认 10，重复 apply 不改变任何运行版本。按经审核的候选正式清单启动，核对回退期 Publication、旧奖励、购买、回忆和在途回执。玩家下一次获授权访问时补记可证明的自主练习，检查已生效周与冻结规则，重复访问资产应稳定。不可通过重置水位、通用重发消息或清空历史手工补账。
- 权益、批次、角色或归档异常时保持相关写入关闭。正常回退只换应用。若发生数据损伤，保存现场和后续 WAL，在独立临时目录、隔离网络按现行手册用已验证全备和连续 WAL 恢复至经核实的一致点。核对迁移、批次、授权、权益、送达和备份点之后的业务增量，防止丢失已提交资产。经批准后再切换并做版本与健康复验，禁止直接覆盖运行目录或回滚整个共享库来处理单一应用故障。实验验证了单机逻辑备份还原和全链路代码恢复，未在生产创建恢复点或切库。

### 4. 观察指标

按已批准的运行批次汇总，避免输出账号、昵称、曲目和消息内容。用现行只读运维连接传入 `psql -v run="$TAIKO_DA2_RUN_ID" -v week="$WEEK_START"`，其中 week 为待查周上海时间周一零点的 Unix 秒数。周内按需检查，避免轮询全历史。

使用[只读检查脚本](../../maintenance/da2/growth_status.sql)。它会在一笔只读事务内返回分区版本和状态、发送意图分组计数、名额或成长越界人数、奖励或羁绊越界人数。脚本已在恢复后的实验库按同一参数形式验证。

```bash
psql -X -v ON_ERROR_STOP=1 -v run="$TAIKO_DA2_RUN_ID" -v week="$WEEK_START" \
  -f maintenance/da2/growth_status.sql
```

运行分区应为 10 / verified，两项越界计数应为零。观察送达未知状态是否持续积压以及队列和连接是否恢复到日常范围。遇到异常先停相关写入、保存只读汇总和错误类别并检查身份、回执及账本，勿重放未知结果的外部消息。
