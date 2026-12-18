# DA2 推荐、练习证据、Makina 与 Bot.Control 隔离验收

2026-12-14，Bot #33。沿用 [导入与晋升说明](da2-growth.md)。以下测试使用独立的合成 PostgreSQL，不接入生产服务。真实离线快照的运行记录和数量由对应迁移报告提供。

## 已晋升运行的批量核验

在专用 QA 库选择已晋升且尚未接收业务变更的运行。主进程需按 `da2.db.laboratory` 的要求显式设置隔离库、端口、私有 Unix socket 和测试授权。以独立进程执行，三个参数分别是原始迁移编号，环境变量指向同一个业务运行。可以仅指定待验收的域。

```bash
TAIKO_DA2_RUN_ID="$RUNTIME" python3 -m da2.check_growth \
  --portfolio-run "$PORTFOLIO" --practice-run "$PRACTICE" --ledger-run "$LEDGER"
```

* 首先只读复算每个推荐、练习证据分区的晋升回执、行数和业务投影摘要，核对账本全部表。发现未验证分区、摘要差异或缺失回执会返回失败。报告仅输出分类计数与错误类别，退出码 0 表示本次所选检查通过。
* 业务读取逐批验证冻结的 Bot 和 Viewer 卡片、反馈事件、持有清单、投递与追赶状态。练习证据逐份核对回执与谱面。账本核对档案、奖励、周预算、任务状态、权益和展示页，同时提供推荐与账本时还核对投递关联。此处沿用已冻结候选，不重新训练或计算推荐模型，不推断跨系统身份。
* 默认在新的 UUID 内抽取可重放记录，演练投递中断与并发重试、练习重复登记、跨周补发、奖励回滚和偏好读回。另起一个独立账本副本验证正价商品的报价、回滚、并发购买、重复请求、权益和装备。只选择已有余额足够且尚未持有该物品的玩家。没有符合条件的玩家时记录 `purchase_skipped_no_eligible_buyer`，不得将其记作购买通过，也不补充余额。两份副本保留在隔离库，工具不自行删除。加入 `--read-only` 可跳过全部写入演练。
* 读取覆盖传入运行中的全部对应分区。写入演练使用样本，不代表每名玩家均通过跨周或支付测试。验收范围不包括 Viewer 页面渲染、线上消息投递、外部支付和完整成绩历史重建。

## 调度与同步目标

`da2.control.seed` 接收显式核验的本地目标列表和版本化推荐参数。调度可用 `catalog_hour`、`catalog_minute`、`retry_seconds` 指定。升级已有策略时保留上海时间 09:42 和 30 秒重试。升级和激活均不生成同步目标。同一运行重新导入时核对完整目标及参数，配置变动须使用新运行。应用角色与导入角色只读取当前运行的策略、调度和目标。同步分发对照完整目标对象后才写入本地 Publication，拒绝未知目标、参数被改动的目标和直接 HTTP 转发。

PG 成绩提交在事务内发送空载荷通知。独立 `PublicationMonitor` 先订阅，再从各自域读取登记玩家和已提交的成绩头。通知只用于唤醒，重新连接、进程启动和定时核对均以持久化成绩头及推荐游标为准。只读成绩快照不触发预计算。PG 路径不依赖 inotify 或旧目录。预计算等待队列驻留内存，重启后从未消费的发布记录重建，重试间隔从 SQL 读取。

## 功能开关与命令路由

使用独立离线备份调用 `da2.control_import.import_snapshot(engine, switch_path, whitelist_bytes, delivery_path=None, manifests=None)`。白名单和可选的各角色 manifest 传入原始字节。可选的路由 SQLite 备份提供消息去重和近期游戏记录。导入使用只读 SQLite、完整性检查、原文摘要及分区读回。单独激活业务运行后调用 `da2.control_import.promote(conn, source_run)`，拒绝未验证分区和冲突的来源。

PG 模式下 Bot 初始化、群开关、白名单、消息去重、命令规则和近期游戏均走 Control。连接归属由 PostgreSQL 会话锁判定，不从历史 PID 文件恢复在线状态。固定版本的 `sakura-command-routing` 在安装回调时使用 PG 实例，安装结束后恢复其原始构造器。Taiko 曲名和已提供的别名从对应 Catalog 运行读取。

## 仍待接入与验证

* 曲库日更只验证 SQL 调度参数与 APScheduler 触发器构造。实际抓取、生成和分发仍涉及外部服务与文件，测试没有执行更新任务。
* maimai 和 pjsk 进程尚未共同切换到 PG 路由。当前曲名匹配只计算 Taiko，另外两类返回 0。继续使用旧文件的进程不会共享在线状态和去重锁。多游戏跨进程路由仍需联合验收。
* 同步只验证本地目标，外部 HTTP 目标禁止使用。真实 Viewer 回执、外部冷却规则与上游调度仍需跨服务验收。以上范围不足以授权生产切换或撤销旧存储权限。

## 本轮新增合成测试

| 测试 | 通过 | 覆盖 |
| --- | ---: | --- |
| `tests/da2/test_growth_acceptance.py` | 2 | 全域校验、独立写入副本、可购买与无合格买家 |
| `tests/da2/test_control_dispatch.py` | 3 | 快照隔离、开关、路由并发、会话锁、真实路由包启动回调 |
| `tests/da2/test_control_schedule.py` | 3 | 调度与目标不可变性、运行隔离、重试、冷启动触发器、拒绝外发、本地发布读回 |
| `test_growth_postgres.py::test_postgres_monitor_notify_rollback_and_restart` | 1 | 事务回滚、提交唤醒、断线重连、重启恢复和事件不重复 |

命令路由测试需提供 `sakura-command-routing==0.1.4`，缺包跳过的项目不计入通过数。

## 真实批次的独立复核

`da2.capture_sqlite.capture` 只对明确清单内的普通文件取数，拒绝软链接、硬链接与 SQLite 边车日志。双次源摘要、目标读回及前后文件身份均一致才封存。原批次按内容摘要集合封存，现行格式额外绑定家族和文件名。对原批次重跑导入需提供 `--verified-scope`，其值来自 `da2.check_snapshot` 将每个离线文件的作用域和 SHA-256 与 PostgreSQL 回执逐一比对后的结果。不得从新扫描的在线文件目录推断原授权清单。

`da2.import_growth` 只接收隔离库私有目录里的副本。默认写入迁移域，明确指定 `--project` 时才把已校验分区投影到独立运行。空库保留来源。引擎行数包含原文行、结构化节点和元数据，业务行数单列。应用读取时使用 live 业务表，按行序和数组顺序核对候选及回执。归档层展开大型候选文档的开销较高，不能把节点数当作业务量。

`da2.replay_feedback` 逐库读取真实事件及其来源键，检查批次归属、顺序和反馈指标。在每个独立测试事务中按原顺序提交两遍，再中断，验证无残留。该测试不触发外部投递。 `da2.delivery_check` 按玩家、回执编号和正文摘要双向对照，单独报告快照范围外、缺失、摘要不匹配和账本未覆盖的推荐投递。不把在途操作自动当作失败重发。

`da2/ops/verify_wave2.sh` 从两仓库调用真实数据检查。使用脚本列出的私有测试库环境变量、运行编号、预期曲库数量、CSV 和当前成绩的独立预期摘要。在从空应用缓存启动的子进程中验证指定链路。推荐链路探针拒绝 Python 层发起的 SQLite、TCP 和 JSON 访问，Viewer 自有联合用例另行禁用 MySQL、SQLite 和业务 JSON。数据源隔离不覆盖所有原生驱动。真实运行有差异时脚本继续检查其他域，最终返回非零。每次执行默认产生新的测试 UUID，禁止指向生产。

### 限定首投增量

只有在原始账本出现首份投递、原推荐和练习集合均缺少对应玩家、明确取得限定授权后，才可对相应文件单独取数。采集传入显式路径集并将账本参数设为 None。新目录单独封存，不扩展原清单。从限定副本执行以下操作。

```sh
python3 -m da2.delivery_delta "$RECEIPT_SNAPSHOT" "$PORTFOLIO" "$PRACTICE"
python3 -m da2.delivery_check "$PORTFOLIO" "$PRACTICE" --delta "$DELIVERY_DELTA"
python3 -m da2.check_growth --portfolio-run "$PORTFOLIO" --practice-run "$PRACTICE" --ledger-run "$LEDGER" --delivery-delta "$DELIVERY_DELTA" --read-only
```

DELIVERY_DELTA 取自第一条命令的 summary.run。核对玩家、批次、动作顺序、投递事件和正文摘要，再核对练习观察对应的登记水位。归档表只记录核验所需的摘要、运行、编号和计数。没有权限读取其他分库或写入业务运行。未指定增量时原批次缺口仍然可复现。
