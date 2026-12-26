# MY MAKINA R2 第三轮数据库验收与操作手册

## 发布判断

已在一次性 PostgreSQL 16.16 和离线 SQLite 上验证主线、候选、旧应用、再恢复候选的实际业务链路。**线上回退须用本文验证过的保护包，保留增长库 v11**。原样旧程序可能把冲突或删除后重现的成绩当作新进步，旧兑换消息重投也可能误购。旧安装器也会拒绝 v11。保护包未准备好或摘要不符时，应保持增长写入关闭，排障后向前恢复。

本轮没有执行生产升级、回退、发布或发送消息。业务数据、口令与授权样例全部合成。服务器标志位、旧程序摘要及生产 schema 元数据只作只读核对。正式部署的时间、停写和真实包验签仍须在 Owner 批准的发布窗口完成。

[新连接预检](r2-round3-seal.md)在 5 和 11 版各验证端点函数、登录有效期、批次授权主键等 10 个故障。与[升级和授权检查](r2-round3-release-audit.md)的 47 个注入场景分开计数。[服务级复验](r2-round3-grants.md)涵盖 20 个服务与域的组合，分别实测原有连接和重连，不以管理员能登录代替应用角色可用。

## 起点与迁移

- 本轮开始时 `origin/main` 为 `7aa8c76a33b20995c3b304ce87889216bb20e83f`。第二轮交接为 `75a11b2e8a744ae8d4747c679b8f0b3a68f9d6e7`。正式旧程序 0.51.1 的整目录摘要与该 main 中 [release.json](../../maintenance/da2/production/release.json) 固定的值一致。
- 只读核对生产 PostgreSQL 16.16 的 `growth.schema_history`，版本 1～5 的摘要与 main 完全一致。运行分区版本仅 5。生产策略元数据中 `pinned_run` 有 156 条，`practice_source` 4 条，`addressable_source` 1 条。增长域现有 37 张受保护表逐名纳入前置校验。未读取玩家记录。
- [旧的全域校验](../../maintenance/da2/wave3_verify.py) 中的固定总数属于早期初始化流程。当前 [Bot 发布入口](../../scripts/deploy_taiko.sh) 调用 [publish.py](../../maintenance/da2/production/publish.py)。本次不改全域校验、不重放初始化脚本，按增长域确切表名、角色、表达式复核，其他域的策略名称和数量保持不变。
- 1 为 `foundation.sql` 将 `@` 换成 `growth` 后的内容，2 为 `growth.sql`。3～11 按文件号连续执行。沿用 [db.py](../../da2/db.py) 的历史摘要和同一事务，不更改任何已发布 SQL。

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
| [11](../../da2/sql/growth_011.sql) | 仅对练习更正凭证建立局部索引 | `dc3b2d9acbb2c28d1956a342f14a060fc8365872e63d977e019bbc80ae6ffcfe` |

### 为什么需要第 10 版

[run_scope.sql](../../maintenance/da2/production/run_scope.sql) 只在配置时处理当时已有的表。若直接在 v5 上执行 6～9，新增表只受 `current_setting('taiko.run_id')` 约束。演练中从 v5 升至 v8 的恢复副本确认新增表缺少登录批次限制。第 10 版对已配置环境逐表补 `pinned_run AS RESTRICTIVE`，读写均要求服务登录对应的 `da2_endpoint.authorized_run()`。新建空库沿用随后执行全域准入的顺序。策略和准入表仅存在一方时拒绝升级。普通建表沿用域 owner，仅创建上述限制策略期间回到管理身份，不向域 owner 增发访问端点的权限。

[增长升级程序](../../da2/ops/growth_upgrade.py)在写入前和提交前分别核对[访问范围](../../da2/ops/growth_permissions.py)与[结构](../../da2/ops/growth_structure.py)。逐一核对全部旧表、新表、序列、角色成员关系、五个登录的连接与 SET ROLE 权限、增长 schema、授权函数、授权表、列级授权、可转授权限和完整策略表达式。旧表只有 `outbox.status` 的 UPDATE 属于正常列级授权，原有 37 张表与新增 10 张表均需受登录批次约束。v6～v9 中新增表可尚未补齐此限制，自 v10 起必须全部具备。未改变旧授权配置。

在 PostgreSQL 16 以 `pg_catalog` 搜索路径核对列、默认值、非空、约束定义及验证状态、索引定义与可用性、序列定义和额外或停用的触发器。生产只读系统目录结果和 main 实验建库均为 523 项，摘要 `f735022589cc90fcb4dbab8d216e8d8749aa60e3de09cbaeee4f508bbac4bac4`。v6、v7、v8 分别为 562、631、641 项。v9、v10 均为 654 项，摘要 `22bab2615390d05725e73a0ecaa4562737dc419c2a447d73dae5dbb01ee2ca85`。v11 为 655 项，摘要 `e231913bec373bcd46289fcb0ec5ecbf5ea67c693af07f7377e759015da0a8a0`。另行检查 15 条具名索引和新增 10 表的各类约束数量。实际库与基线不同先核查差异，不能直接用现场摘要替换预期。独立[发布复查](r2-round3-release-audit.md)覆盖 47 次授权故障。对既有奖励列撤销非空、修改序列步长、禁用约束触发器、改变授权函数属性或开放授权表读权限也分别验证了事务拒绝。

### 新库首次批量写入

第 11 版保留原有唯一键和原始事实。在首批发布后、统计信息更新前，带 RLS 的 PostgreSQL 曾为每个候选重复读取同一账号。真实应用角色下用 1,200 条合成事实核对 301 个编号，旧计划检查 361,200 行。现在只对 `revision/` 开头的键另建索引，按玩家与完整更正键定位，再核对谱面和先后编号。外层至多遍历本次测试的 1,200 行一次。另一个跨页查询沿用第 6 版的发布批次索引，改为取同谱同批的一条后继记录，避免把同一批拆到两页。[开销回归](../../tests/da2/test_makina_r2_cost.py)同时断言被替代的旧行不出现在结果中，跨页同批只出现一次。

SQLite 离线迁移建立同条件索引，校验列、局部索引标记、外键和数据完整性。两个后端均不改历史记录，不引入额外权限或新数据表。PG 在原停写事务内构建索引，需读一遍现有练习表。实际窗口须按现场表大小预留时间和空间。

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
- 单机临时库 `pg_dump -Fc` 后在同一实验实例新建库并 `pg_restore --exit-on-error`。逐项对比 364 个表和序列的内容、owner、ACL 及序列位置。一次实测转储 1,161,750 字节，演练终点库 26,188,823 字节。恢复副本逐版验证 v5～v11 的全部结构与授权，撤销后另测 5→8→11，随后删除。
- 主路径 5→11 一次事务只推进两个同版本且全分区已验证的 runtime，隔离与归档保留 v5。除 schema 历史、运行版本外，升级前全部内容保持不变。升级后 375 个关系，重复 apply 和只读复核均无变化，恢复候选时 `advanced=0`。
- 分别在 6、7、8、9、10、11 末尾注入事务错误，逐次回到原副本内容。错系统、错运行批次、缺 pin、越权角色、隔离分区、脚本断号、旧摘要差异均拒绝。持有应用运行表读锁时升级超时并撤销，不断开对方连接。
- 后置检查在事务提交前拒绝漏建索引。另以 13 个独立故障复核已装库，涵盖移除 pin、宽松 runtime、跨域表授权、送达记录删除、序列撤权与越权、列授权、转授权、缺约束、未验证约束、同名错误索引、缺失局部索引条件和同名恒真检查。每次故障随事务回滚。
- [权限验收](../../tests/da2/r2c_upgrade_policies.py) 实际以 Bot、worker、timer 登录测试增长读写。Viewer 和 sync 不能进入增长域。五种登录均不能切换成 owner 或 loader。同名玩家位于另一运行批次时，即使替换会话 run_id，三个允许登录对十张表的跨批次读取与插入各 30 次均被隔离。验证外键、唯一键、状态、回顾修订、位置约束和送达记录不可改写。池中连续成功与取消后无计算锁残留。
- SQLite 复用原离线升级机制，核对等价业务表与索引，执行 `integrity_check` 和 `foreign_key_check`。PostgreSQL 业务路径强制禁止落回本地 SQLite，两者使用互不共享的合成账号目录。

## 实际业务结果

先验证原样 main 的正常路径，再用下节保护包单独复验，包括冲突成绩、删除重现、局部发布、消息重投等异常路径。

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

### 正式回退路径的实测差异

| 阶段 | 累计 EXP | 累计星砂 | 羁绊计入 | 星砂余额 | 奖励行 | 事件行 | 库存 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 升级后进入维护 | 1645 | 1375 | 37 | 985 | 26 | 7 | 10 |
| 维护期间跨周练习、收到推荐 | 1645 | 1375 | 37 | 985 | 26 | 7 | 10 |
| 恢复候选，再次结算 | 1720 | 1445 | 43 | 1055 | 47 | 30 | 11 |

两个数据库分别得到完全相同的结果。维护期间不推进旧结算和送达消费水位。恢复时从保留的合成 Publication 和原推荐回执重建真实区间，连续两周各补 2 点羁绊。3 号目标从 910000 的普通达成到 950000 的金合格均有独立事实。一次看到两档只按最终金合格结 10 EXP 和 10 星砂，分次访问则是先 6 后 4。写入时点和合并方式会影响奖励行数，逐项核对玩家资产、每周名额与目标总额，未发现重复。无证据的历史不按恢复日期发奖。

## 旧版反例与临时保护包

原样 main 回退可通过常规旅程。`da2.ops.production.validate` 的新连接核对运行版本和数据库实际最大历史版本，两者同为 11 时可正常读写。把运行版本单独改成 5 后确实拒绝。旧 `da2.db.install` 面对 v11 会报 `unexpected schema history`，回退期间严禁用它安装或降级。

`--probe-legacy` 单独在回退期间向已送达的 3 号目标加入重复分数行，游玩计数从 8 变成两个互相冲突的值，异常高分为 982000。原 PG 逻辑提前选定高分，旧结算写入 play、growth-pb、两条 goal，消耗名额并多给 20 EXP 和 20 星砂。断言如实失败，累计值由 1645 / 1375 变为 1665 / 1395。

`--probe-deletion` 在另一套临时库删除已有 8 次的 3 号成绩，再换成计数 1。原 main 在该恢复记录上写入 play 和 goal，误发 10 EXP 以及 10 星砂。保护包保留已核实的计数下限和中断位置，验证整行删除和直接重置两种路径。重现一次、恢复到旧计数、首次重新越过旧下限均不发奖，其后同谱的可信前后记录可以正常达成。

仅过滤本次奖励仍有问题。下一份完整成绩明确为 820000，旧版仍会用 982000 作为历史下限，挡住 910000 的真实进步。修复在提取观察时消除冲突行的计数值，保留既有可信计数下限，再等新的完整观察。原始提交保留可查。回退还须拒绝不完整提交替换正式当前头。使用真实 `slim.write_delta` 复现局部提交。最终保护程序在整个回退窗口对所有账号暂停 Makina 结算。只有恢复已审核候选且账号有完整可信凭据后才继续。SQLite 的局部文档同样不得产生奖励。

[保护包生成器](../../maintenance/da2/makina_rollback.py) 固定原 main、旧版观察校验 `fa513ce997fba990e2dab9fba132f9ba62b91308`，以及成绩写入与读取修复 `643470c1e1b001611dde5016fd576c2d5b8d95ff`。保留主线普通推荐及签收。新旧读取器在当前对象的返回值个数上不同，覆盖包只给 v5 返回其原来的三项。完整与局部凭据、手动归档、曲号变化、Hiroba 明确计数和曲库补录同样使用修复后的逻辑，见[成绩复审](r2-round3-slim-review.md)。使用[维护入口](../../maintenance/da2/rollback/service.py)和禁写引擎暂停 Makina 结算、购买、改装与个人展示。最近推荐不展示推断达成或当前分数，防止重绑后读错。维护消息与候选沿用同一[请求身份](../../taiko_bot/makina/request_identity.py)，先把拒绝处理标记写入既有事务收件表，再核对实际收件人。只有首次出现且地址与提及都匹配的请求才回复一次维护提示。即便解绑期间或发送失败后重投也不执行兑换。仅有运行批次作用域内的不可逆操作标识，无玩家、群、外部消息 ID 或命令原文。正常程序和旧安装器均不改，临时程序只供回退窗口使用。

| 对象 | SHA-256 |
| --- | --- |
| 原程序 0.51.1 整树 | `8d829835cdc1edead370f939316cb78d6857881ea3d02553e23d26b54f5d63c0` |
| 17 个覆盖文件的 ZIP，174,778 字节 | `3ad41e7d0301b4ec243c4c2e860c94d07e403116e41fa3c2ef1c61a930548fcc` |
| 元数据 JSON | `0081ad57a3283f465366be91f38993d3166df3410bcf26caa1359105248c5fde` |
| 完整保护程序 0.51.1 整树 | `19d2211e675f05fc54804881ffbba2d081c3968c3be7866910167761994b0986` |

暂存时 `umask 077`。保护包内部程序目录为 0755，普通文件为 0644，原可执行文件为 0755。演练实测错误的目录权限 0700 或 0775、模块权限 0600、篡改脚本、损坏 zip 和不一致元数据均应拒绝。仅可将已核验的 `bot/` 交给受信安装器，禁止直接从私有暂存目录启动。

现场只保留 `/var/tmp/taiko-makina-r2c-rollback-3ad41e7d/overlay/makina-rollback.{zip,json}`，目录 0700，文件 0600。它们只供复核。正式回退应从 Owner 审核的源码和旧程序重新生成，核对上表，拒用来源不明的临时目录。若旧包、版本、依赖或提交改变，先重新审阅并完整复跑。以下命令只在独立暂存目录生成和验证，不更新任何发布配置。

```bash
set -euo pipefail
umask 077
work=$(mktemp -d /var/tmp/makina-rehearsal.XXXXXXXX)
old=/opt/taiko-da2/bot-0.51.1-8d829835cd/bot
python3 -IB maintenance/da2/makina_rollback.py --installed "$old" --output "$work/guarded" --stage
sha256sum "$work/guarded"/makina-rollback.{json,zip}
(cd "$work/guarded/bot" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum)
DA2_PG_BIN=/opt/taiko-pg/16.16/bin "$QA_PYTHON" -IB tests/da2/r2c_upgrade.py --guarded "$work/guarded"
DA2_PG_BIN=/opt/taiko-pg/16.16/bin "$QA_PYTHON" -IB tests/da2/test_makina_r2c_release_audit.py --guarded "$work/guarded"
```

驱动对 zip、元数据、修复文件和原样保留的应用文件分别注入改动，包括新增请求身份文件和消息适配入口，均被拒绝。只运行复制到隔离环境的已核验代码。保护包反例实测为两个库均零事件、零奖励，完整起点后 910000 普通达成、950000 升金，恢复后的资产与两条实测路径逐项核对一致。生成前后原程序目录摘要相同。关闭演练后只清理自己新建的工作目录。旧程序及私有依赖不入库。临时包在候选恢复、核对通过并结束该次回退保障窗口后撤下。

### 直接用候选制品演练

前述演练已覆盖源代码和受保护的旧应用。另用[打包核验](r2-round3-packaging.md)的独立整树摘要，先在私有 `/var/tmp` 工作目录中暂存候选的 `bot`。仍使用 QA 解释器和临时库。不要传入生产安装目录。将 `EXPECTED_SHA256` 设为经审核的构建摘要，不能从即将加载的目录临时自签。

```bash
mkdir -m 700 -- "${work:?}/candidate"
cp -a -- "${RC_BOT:?}" "$work/candidate/bot"
STAGED_BOT="$work/candidate/bot"
DA2_PG_BIN=/opt/taiko-pg/16.16/bin "$QA_PYTHON" -IB tests/da2/r2c_upgrade.py \
  --artifact "${STAGED_BOT:?}" "${EXPECTED_SHA256:?}" --guarded "$work/guarded"
```

驱动校验输入摘要和隔离副本，分开存放夹具和程序。迁移、角色核实、结算与恢复都从临时 Bot 加载。健康检查和第 1、4 周回访 SQL 与正式流程相同，从管理工具目录执行。结束时再次校验整树。另注入替换迁移内容的反例，在加载程序前拒绝。制品的 5→11→保护回退→11 实测通过，包括 364 个关系的迁移对照、失败回滚、锁超时、重复升级、PG 与 SQLite 的完整资产旅程及管理查询。主线与候选使用独立解释器，演练结束即清理。

### 最后一次候选制品往返

`f164c1d` 的 [1 月实验包](r2-round3-packaging.md)分别走两条完整路径，旧版仍用 `7aa8c76`，两条都覆盖 PostgreSQL 和 SQLite。保护回退校验 17 个文件，恢复后 47 行奖励、30 行成长事实、11 件物品。原样主线回退会提前产生部分奖励，恢复后 49 行，成长事实和最终余额一致。两种行数的原因见前面的分次付款说明。原样主线仍不安全，独立的重复购买反例会额外扣 800 星砂。

同批另以独立实验库对权限、冷切换中断和旧请求重投做故障注入。对增长库 5、10、11 版分别注入 15、16、16 项权限或隔离故障，逐一证实拒绝与修复。受保护期间，20 次投递只产生 3 条维护提示，重放同组消息没有新提示。恢复后资产仍是 985 星砂，只有新的明确购买才扣 800，余额 185。再次暂停和恢复都未重扣。两项制品演练和独立故障复查均成功退出，自建实验库、数据与凭据已清理。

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

1. 记录当前程序和完整摘要，确认旧程序可重建、保护包通过上节演练，候选整包包含 `da2/ops/growth_{upgrade,permissions,structure}.py`、完整 1～11 SQL 及所有候选运行资源。比对 Owner 批准的整树摘要。程序目录由受信发布账号持有，服务用户只读，目录与文件不得允许组或其他用户写入，不接受符号链接、未知文件及字节码。临时目录不能直接作为运行路径。
2. 核对 `taiko-da2-pg.service` 运行，保留 `/etc/taiko-da2/{maintenance,accepted-run.env,internal.env}`，确认没有 `/run/taiko-da2-edge.open`。既有标记是发布环境前置检查，不能代替停写。隔离演练之外只验证了 `taiko-pg` 对管理解释器和上述标记的路径可达性，未读取这些配置内容。
3. 保留现有已验证单份全备及连续 WAL，核对最近备份时间、归档与剩余空间。记录窗口开始时刻、LSN、运行批次、队列深度、版本和资产汇总。若备份过期、WAL 中断或验证失败，先按现行手册补齐并验证。仅在授权维护时执行主动复验或轮换。无需另建长期副本或异机。下例在受控 root 会话中使用既有环境，勿回显环境内容。

```bash
set -euo pipefail
. /etc/taiko-da2/instance.env
. /etc/taiko-da2/accepted-run.env
(cd / && unshare --net runuser -u taiko-pg -- env -i PATH=/opt/taiko-pg/16.16/bin:/usr/bin:/bin \
  /opt/taiko-da2/current/bin/python -IB -m da2.ops.local_backup --scope taiko-full \
  --system-id "$TAIKO_DA2_SYSTEM_ID" --verify --dry-run)
systemctl list-timers taiko-da2-backup.timer taiko-da2-watch.timer
journalctl -u taiko-da2-backup.service -u taiko-da2-watch.service -n 30
```

这里的 `--verify --dry-run` 只检查环境、归档和已有备份元数据，不会校验全量文件、重放 WAL 或证明已有可用全备。还要核对 `/var/lib/taiko-da2-backup/current.json` 有完整且未过期的 `verified` 记录、最近成功的验证日志和连续归档。若需主动重放，按上述备份手册在维护窗口内使用 `--verify --apply`。该操作生成归档还原点并在临时目录重放，预留空间，禁止并行执行 DDL。

以下命令在已批准的发布工作目录中只核实制品。安装目录由审核后的清单计算。对候选与回退包分别运行，确认摘要和路径与审批一致。正式冷启动会在复制前和启动前重复校验。见[模拟校验和服务重试](r2-round3-cold.md)。

审批变量按[操作手册](../../docs/makina/r2-round3-runbook.md)分程序从独立批准记录填写。每套程序在独立会话核实，首次上线用 `first`，受保护回退用 `rollback`，恢复已经启用的版本用 `resume`。安装目录外层和内层目录均为 0755，普通文件为 0644 或 0755，归授权发布身份所有。始终保留单独的私有签核文件。候选与保护程序的清单、发布目录及批准摘要不可混用。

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
TAIKO_DA2_COLD=1 python3 -IB - "$PWD/maintenance/da2/production" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from publish import artifact, verify_runtime, verify_bot
import os
if artifact("bot")[0] != os.environ["APPROVED_BOT_VERSION"]:
    raise SystemExit("unexpected approved version")
verify_runtime()
verify_bot()
version, installed, expected = artifact("bot")
print(version, installed / "bot", expected)
PY
```

### 2. 仅升级增长域

将 `RC_BOT` 固定为上一步已核验的候选安装目录。首次迁移时直接设为候选的 `INSTALLED_BOT`。回退期间的管理检查也要指向这一份候选程序，勿用保护程序目录。管理解释器须能访问此目录，核实所导入管理模块来自候选包。旧管理环境的同名模块不能用于此次迁移。下例通过脚本显式限定导入根，PG 端点固定为当前架构的本机 Unix socket，不接受 DSN。候选审批会话和保护包切换会话分开。回退期间只在候选会话核查版本。初次发布用 `first`，已启用后的恢复核查用 `resume`。只有独立核验通过后才可设定下方只读变量。

```bash
case "${APPROVED_BOT_PHASE:?}" in first|resume) ;; *) exit 64 ;; esac
readonly RC_BOT="${INSTALLED_BOT:?}" RC_HASH="${APPROVED_BOT_SHA256:?}"
check_growth_release() {
  local actual
  test "$RC_BOT" = "$INSTALLED_BOT" || return 64
  actual=$(cd "$RC_BOT" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum) || return 1
  test "${actual%% *}" = "$RC_HASH" || return 1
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

预检只读，起点应为 `before=after=5,target=11`。与审核基线不同先查清原因。核对五个服务登录、批次和实际运行角色，排空增长写入，暂停 `taiko-da2-practice.timer` 和持有增长域权限的 Bot、worker、timer，并暂停写入成绩的 sync。sync 不获授增长域权限。核实没有遗留任务或未结束事务。记录 `taiko-da2-backup.timer` 原状态后暂停该计时器。等已经开始的 `taiko-da2-backup.service` 正常完成并核实成功，避免校验期间跨越两个结构摘要。不要中止备份、停用连续 WAL 归档或停掉 PG。确认无人并行启动手动备份或发布。准备好候选和保护包后才在同一受控会话按顺序执行。

```bash
check_growth_release --apply
check_growth_release --dry-run
```

程序以 `taiko-pg` 本机管理身份确认 PG16、数据目录、系统标识、主库状态、角色和授权批次，持有现有迁移 advisory 事务锁及 `growth.migration_run` 排他锁。三秒获取锁失败即退出。迁移后同事务复核授权、RLS、约束、索引和全部批次版本，任一差异都会回滚。预期 `after=11,target=11`，实际推进数量应等于本机核实的完整运行批次数，不能套用实验的两个批次。任何超时或失联先用 dry-run 确认提交结果。DDL 结束并确认结构和归档正常后，按变更前记录恢复原来启用的备份计时器，确认下一次执行计划与最近一次备份验证。失败回退也要核对这些状态。

### 3. 启动、检查和回退

- 完整升级成功后，按[正式操作手册](../../docs/makina/r2-round3-runbook.md)导出同一套独立审批信息，复核 `first` 阶段后才可冷启动。验证服务、套接字、周期 timer、增长登录、投递回执、score / portfolio 队列、PG 锁及长事务。冷模式重试即使单元文件未变化，也要重新加载 worker、timer、sync、bot、read、compute、account，并逐个检查 active。可选目录客户端只恢复在用实例。官方 QQ 和 OneBot 的实机验收由正式窗口另行安排。
- 升级未提交时，保持写入暂停，确认旧历史完整且 dry-run 仍为 5，按旧程序正常恢复。数据库已提交且需要应用回退时保留 v11、候选升级工具和所有新记录。排空增长写入，先复核 dry-run 仍为 11。保护包通过重新生成、逐文件、整包和目录权限核验后，才允许由授权发布人将其作为独立制品安装。按重新核对的 `meta["bot"]` 中版本和完整摘要前十位生成路径，本次实测为 `/opt/taiko-da2/bot-0.51.1-19d2211e67/bot`。在单独的、已审核的临时发布工作目录中仅将清单的 bot 项换为上方 JSON 的 `bot` 值，核对版本与摘要，按相同冷模式入口指定 0.51.1、`rollback` 阶段、受保护整树摘要、安装路径和私有 JSON 的绝对路径。发布工具固定上表的 JSON 摘要，重新生成的任何差异都须停止并重做演练与审核。保留原主线、候选及正式清单。不得原地覆盖旧安装、不执行旧安装器或 down SQL。
- 重新恢复候选前再次排空增长写入，用候选工具确认 11，重复 apply 不改变任何运行版本。确认已经启用后按经审核的原候选清单与 `resume` 阶段启动，核对回退期 Publication、旧奖励、购买、回忆和在途回执。玩家下一次获授权访问时补记可证明的自主练习，检查已生效周与冻结规则，重复访问资产应稳定。不可通过重置水位、通用重发消息或清空历史手工补账。
- 权益、批次、角色或归档异常时保持相关写入关闭。正常回退只换应用。若发生数据损伤，保存现场和后续 WAL，在独立临时目录、隔离网络按现行手册用已验证全备和连续 WAL 恢复至经核实的一致点。核对迁移、批次、授权、权益、送达和备份点之后的业务增量，防止丢失已提交资产。经批准后再切换并做版本与健康复验，禁止直接覆盖运行目录或回滚整个共享库来处理单一应用故障。实验验证了单机逻辑备份还原和全链路代码恢复，未在生产创建恢复点或切库。

### 4. 观察指标

日常健康检查与复盘分开。以下只读健康脚本还返回已确认送达的重试队列数、最早一次队列更新时间和待补推荐缺口数。发送意图中的 `unknown` 可以是结果未知的旧操作，不能直接等同于待发。仅观察数量与年龄趋势，不能据此重发或重复扣款。需要比较完整周的来访与练习时另用[回访脚本](../../maintenance/da2/growth_followup.sql)。两个脚本都将等待锁限制在 1 秒，每条语句限 10 秒。超时须另择低峰核对。

按已批准的运行批次汇总，避免输出账号、昵称、曲目和消息内容。使用本机管理身份运行受审只读事务，`WEEK_START` 为待查周上海时间周一零点的 Unix 秒数。周内按需检查，避免轮询全历史。

使用[只读检查脚本](../../maintenance/da2/growth_status.sql)。它会在一笔只读事务内返回分区版本和状态、上海周一日期、发送意图分组计数、名额或成长越界人数、奖励或羁绊越界人数。查不到唯一运行分区、把周一填成 UTC 零点、传入毫秒或偏差一秒都会在输出统计前报错。核对回显日期，确认没有错选整周。脚本已在恢复后的实验库按同一参数形式验证。

```bash
set -euo pipefail
cd "${APPROVED_RELEASE_DIR:?}"
runuser -u taiko-pg -- env -i PATH=/usr/bin:/bin /opt/taiko-pg/16.16/bin/psql -Xw \
  -h /run/taiko-da2-pg -p 55432 -U taiko_db_admin -d taiko_da2 -v ON_ERROR_STOP=1 \
  -v run="${TAIKO_DA2_RUN_ID:?}" -v week="${WEEK_START:?}" -f - < maintenance/da2/growth_status.sql
```

运行分区应为 11 / verified，两项越界计数应为零。观察送达未知状态是否持续积压以及队列和连接是否恢复到日常范围。遇到异常先停相关写入、保存只读汇总和错误类别并检查身份、回执及账本，勿重放未知结果的外部消息。
