# MY MAKINA R2 第三轮 · 遗留问题、复测与独立审查

本页区分原缺陷、基线问题、用例准备和本轮复审中新发现的错误。末尾提供实际执行组和复测入口。所有账号、练习和投递均为合成或隔离实验。与客户端和真实运行有关的限制见[放行后的检查](../../docs/makina/r2-round3-runbook.md#最小实机验收)。

## 第一轮与第二轮的问题

| 发现 | 改动和验证结果 |
|---|---|
| 从未使用推荐，三周练喜欢的歌仍无进度 | 已按本轮授权变更。国服和 Hiroba 从可信起点识别新练习。纯自主旅程能走到月报、第一章、周年。一个专练账号五年实际核到 780 次游玩、260 个基础名额。没有目标奖励。[来源](r2-round3-producer.md) · [旅程](r2-round3-journeys.md) · [经济](r2-round3-economy.md) |
| 旧成绩很多、缺行或回滚后重读容易误领 | 先建可追溯的来源起点。逐谱核实增量，重置、缺页、换绑、撤权、迟到记录分开处理。无可靠周次时只保留有依据的变化。[中断](r2-round3-interruptions.md) · [跨期](r2-round3-cutover.md) · [补证](r2-round3-equivalence.md) |
| 同谱多个目标、跨批次或两条路径重复消费 | 自选与推荐进同一本周账，目标奖励再按原送达、签发基线和已付金额核定。核实同周先后顺序、跨周、普通后升金、一次合并、封顶后补证和领取后撤回凭据。[归属](r2-round3-final-attribution.md) · [纯自主修复](r2-round3-self-recovery.md) |
| 第三张金合格差 41,200 排在差 2,000 前，八个刷分目标挤掉别的方向 | 保留第一、二轮反例。按正在争取的那条分数线分组，限制同方向的重复展示。目标与同谱自选建议合并展示时保留原始目标身份。[旧反例](../../tests/makina/test_r2b_goals.py) · [本轮反例](r2-round3-goals.md) |
| 820,000 对 900,000 和 940,000，预测改变后 LONG 还能进主页 | 空预测、ready_now、reasonable_stretch 均退出自动首页、热身、普通延续和周信自动建议。仅远目标时允许不选。保留主动进入。差 410 的普通 A 优先于差 40,000 的金合格 B。逐一检查 512 种距离组合、54 组高难与通关率、768 组选曲排序。[排序与组合](r2-round3-goals.md) · [卡关与重选](r2-round3-rc-goals.md) |
| 旧库验收到第二轮才开始，且只退程序的结论证据不足 | 从主线实际 v5 安装，逐次验证 6～11，并做主线→候选→原主线→候选。证实旧版能启动但会错误写入。正式路径改用已验保护包，再恢复候选。[数据库](r2-round3-database.md) · [发布故障注入](r2-round3-release-audit.md) |
| 推荐与共用存储 4 个失败、PG 19 个失败、9 个跳过、Owner 导入失败 | 用主线和第二轮独立复现。清理过时夹具，补齐临时库、字体、依赖和独立导入，修正主线实际写入与授权问题。保留逐个用例的原因、预期及对照数据。复测无跳过。[逐项清单](r2-round3-shared-tests.md) · [SLIM 复审](r2-round3-slim-review.md) |
| 每次新增重新处理历史、反复建连与图片内存高 | 按成绩变化、进度和受影响周期更新，保留全量深审和可恢复的进度。四版同环境比较，真实登录开销单列。文字延迟尚高于参考值。[性能](r2-round3-performance.md) · [内存与并发](r2-round3-resources.md) |
| 发送中断、回执丢失、确认前撤权或重复庆祝 | 发送前保留意图，核实账号、请求、租约与权限。实际发送后区分成功、失败与未知，允许修复回执。对重投、断线和改绑验证有无发送及实际数据库写入。[异常恢复](r2-round3-reliability.md) · [独立复测](r2-round3-transport-audit.md) |
| 综合练习周信的加入两首、上一封、分享均无法继续 | 四项均有可重放结果，重新按图文与文字版全量点击，外部入口只说明边界。[离线回放](r2-round3-review.md) · [按钮与命令](r2-round3-commands.md) |
| 旧提示过度依赖推荐，长期回复重复或误推断时间与心情 | 按替换变量后的可见文本审阅。补齐自主记录和无 PB 反馈，保留明确时间与可信区间的区别。以真实图文在手机宽度复查。[文案](r2-round3-voice.md) · [图文](r2-round3-visual.md) |
| 多处起始日、过期启动与已生效权益混淆 | 统一首个候选周一，分别安装 2027-01-04 和顺延至 02-01 的实验包。首发已过期时拒绝，原日历恢复路径另验。[制品](r2-round3-packaging.md) · [冷启动](r2-round3-cold.md) |
| 用补发、重复点击或尚未成熟的窗口推断留存 | 只数可核实的账号、首次确认的信件、事务中的实际改动及有效练习。保留待观察人数。W0/W1/W4 与更细的离线分析分别报告。[回访定义与反例](r2-visits.md) |

## 多轮独立复核

先用旧代码或独立算法复现，再核查玩家实际收到的内容、原始凭据和事务结果。下表按风险列出后来才暴露的用例。各轮都继续保留曾经使程序失败的输入。

| 审查范围 | 补充的关键反例及结果 |
|---|---|
| 迁移、回退、授权 | 角色相同但 run 不同、约束同名却失效、启动预检后换库、切换中途被中断、旧购买重投。按原角色拒绝错库错批，先验证制品再切换。[权限边界](r2-round3-seal.md) · [冷切换](r2-round3-cold.md) · [完整回退](r2-round3-database.md) |
| 自主练习与账本 | 旧发布缺一页、恢复后原来的 PB 不再成立、同谱多周、一次提交 1,027 张谱。逐项复核练习事实、原归属、纠正后的回忆和已付权益。[全量独立对账](r2-round3-progress-audit.md) · [终审](r2-round3-parity.md) · [回忆](r2-round3-album.md) |
| 可达性与授权 | 绑定已变、同谱旧目标、连续五次没有突破、新建议被旧自选占位。满 8 项仍可凭新证据重选原位，不能覆盖已有推荐。[选曲复查](r2-round3-rc-goals.md) · [旧凭据重选](../../tests/makina/test_r2c_list_recovery.py) |
| 进度与成本 | 跨页重复、10 万条集中在同一谱、统计信息过时、大量未结目标、已有进度缺字段。保守回读原件，按原算法核对正文和累计进度。[单谱](r2-round3-single.md) · [归档](r2-round3-period-cost.md) · [重建](r2-round3-rebuild.md) |
| 角色与体验 | 重试时只有升级、无新游玩误提示，跨端回顾与周年日期不一致，长曲名、匿名卡与文字回退。按证据修正文案和图像，收到回执才确认送达。[章节](r2-round3-chapter-review.md) · [图文终审](r2-round3-visual.md) |
| 真实操作与发送 | 群聊中他人点击、同账号切换、送达后回执写失败、两进程争抢超时请求。复核键盘归属、匿名化、原会话和实际传输次数。[隐私](r2-round3-privacy.md) · [传输边界](r2-round3-transport-audit.md) · [六条旅程](r2-round3-journeys.md) |

## 实际执行组

最终两套完整回归和三组共用复查的程序为 `f164c1db1aeccce28e9b932d83be9bc2e977ff4d`。共用测试在相应修复集成后运行，以独立实验库或独立进程分组。不同轮次、定向组、安装包、子测试和性能探针有交集，不相加为一个总数。

| 组别 | 结果 | 可重现的范围 |
|---|---|---|
| Makina 隔离套件 | **1,126 通过**，1,507.309 秒 | `tests/makina/run_qa.py` 默认发现全部 `test*.py`，结束后另重放历史报告 |
| 增长库和 Makina PG 集成 | **344 通过**，1,482.20 秒 | `test_growth_postgres.py` 加 `tests/da2/test_makina_*.py` 匹配的 41 个文件，共 42 个文件 |
| 共用成绩、目录、推荐、展示 | 187 通过，2,592 个子测试通过，193.35 秒 | [原组及逐项诊断](r2-round3-shared-tests.md)，包含原先跳过的 9 项 |
| 原增长验收、迁移、推荐槽和速度名 | 35 通过，72.55 秒 | `tests/da2/test_{growth_postgres,growth_acceptance,makina_r2_migration,makina_r2b_delivery,portfolio_slot}.py` 及 `tests/recommendation_pilot/test_recommendation_speed_name.py` |
| 调度、目录、发行与同步 | 47 通过，20 个子测试通过，17.54 秒 | `tests/da2/test_{wave2,catalog_integrity,catalog_outage,title_publication,groupmate,control_schedule,control_dispatch}.py` 及 `tests/server/test_publication_sync.py` |
| 共用回复与图片送达 | 77 通过，14 个子测试通过，4.65 秒 | `tests/lifecycle/test_hiroba_{update_reply,reply_budget}.py`、`tests/test_{qq_image_delivery,fixed_fumen_url}.py`、`tests/performance/test_qq_dispatch.py` |
| 账号、绑定、Hiroba 来源、历史保存 | 34、21、1 分组通过 | [账号链及主线对照](r2-round3-shared-tests.md#绑定教程账号与上游来源) |
| 地区曲库、原生绑定、推荐提示、进度和 QQ、维护、Bxx | 31、21、3、51、17、20 分组通过，另有 6 与 67 个子测试 | [共用调用链](r2-round3-shared-tests.md#最终代码的共用调用链) |
| 同秒写、礼物来源与分享撤回 | 原核价反例在两库均复现并修复。改动后设备宽度与装扮等 49 项、传输及隐私等 74 项、PG 7 项通过。另验分享时撤权和故障恢复 | [操作测试](../../tests/makina/test_r2c_action_snapshot.py)及[交错时点](r2-round3-transport-audit.md#同秒操作核价和撤回)，含两个进程交错核价及成交 |
| 旧清单重选与周信回执补证 | 隔离 72 通过，66.013 秒。PG 18 通过，76.17 秒 | 同谱重选、满清单、推荐原权利、重复与更正后的实际改动，已纳入整组 |
| 正式路径预检、打包和切换 | 40 通过，1.76 秒。另有五次切换、十次预期拒绝 | `test_live_publisher.py` 及 `test_makina_r2c_{cold,transition,release_audit,package}.py`，[切换](r2-round3-cold.md) |
| 已安装程序 | 两种日历分别 104 通过，92.060 和 92.296 秒 | [受限身份的制品验证](r2-round3-packaging.md)检查 242 个加载位置、资源及完整合成账号旅程 |
| 双库正式切换与保护回退 | 两条业务对照和独立故障复查均按预期通过 | [升级入口、回退和恢复](r2-round3-database.md)，用原样主线故意触发的异常不计作通过安全回退的证据 |
| 命令和离线体验 | 402 种命令输入，330 种内部按钮去向。回放 1,263 条回复，1,178 条可点击路径 | [命令逐条导出](r2-round3-commands.tsv)与[离线复验](r2-round3-review.md)。媒体和文字版各用 Chromium 检查三个视口，无浏览器错误或外部请求，最终重建与交付目录逐文件相同 |

两套完整回归的输出分别为 `Ran 1126 tests in 1507.309s / OK` 和 `344 passed in 1482.20s`，均零失败、零跳过。隔离检查的外部访问违规为 0。另逐字节核对 5 份 `r0.1.1-*` 报告、`continuous-candidate.json`、`continuous-candidate.md` 和本轮命令表，均与仓库一致。玩家指南补充 Hiroba 采集条件与基础奖励说明后另跑 `test_r2b_guide.py`、`test_r2c_commands.py`，16 项通过。402 条命令记录重建后的 SHA-256 仍为 `e81d9833cc7efb30f77c7060b0b970eb7cf66560dacc1a94e527dea7cb5ca0f6`。

共用回复组的 7 条警告是可选字符串相似度扩展未安装及 QQ 适配器旧 `dict` 接口。补测出现的相同类型已在共用报告单列。没有把跳过、导入失败、未收集的目录或真实客户端当作通过。其他与本次修改无关的项目和业务没有进行无差别全量运行。

## 复测方法

本轮使用 Python 3.11、pytest 9.0.2、psycopg2 2.9.13、Pillow 11.3.0、NoneBot 2.5.0、QQ 适配器 1.7.3、OneBot 适配器 2.4.6。预先准备项目运行和测试依赖、公开中文字体、`da2_identity`、`sakura_command_routing` 0.1.6。完整 Git 对象用于跨版本读取。先在候选仓库运行以下隔离组。

```bash
set -eu
work=$(mktemp -d)
unset TAIKO_DA2_RUN_ID TAIKO_DA2_MODE TAIKO_CENTER_ROOT TAIKO_USERDATA_DIR TAIKO_R21_STATE TAIKO_MAKINA_STATE
unset PGHOST PGDATABASE PGPORT PGUSER PGSERVICE PGPASSWORD
export QA_RUN_DIR="$work" QA_RUN_TMPDIR="$work/tmp" QA_EVIDENCE_DIR="$work/evidence" TMPDIR="$work/tmp"
mkdir "$QA_RUN_TMPDIR" "$QA_EVIDENCE_DIR"
unshare -n python -I -B tests/makina/run_qa.py
cmp "$QA_EVIDENCE_DIR/r2c-commands.tsv" reports/makina/r2-round3-commands.tsv
```

PG 集成由独立的 PostgreSQL 16.16 实例提供。按[项目实验库配置](../../docs/da2-postgresql.md)使用普通系统用户初始化新临时目录下的 `db`，启动时禁止 TCP，套接字放入同一个私有临时目录。每组使用新的 `da2_*_test` 空库。无需导入真实账号，也无需运行同页其他业务组。`laboratory()` 会检查目录、Unix 连接、当前库名和角色。下方变量必须来自新建的可销毁实例，SLIM 另按同一实例建立临时数据库。初始化和运行 PG 使用非特权系统用户。调用 `unshare -n` 和 `ip link` 的独立测试进程需要相应的命名空间与网络管理权限，并须能访问该测试套接字。切换身份后只设置实验地址、端口、库名与上述 QA 路径。将 PG16 的 `psql` 所在目录加入 `PATH` 或用 `DA2_PG_BIN` 指定该目录。

```bash
export TAIKO_ALLOW_TEST_DB_MUTATION=1
export PYTHONPATH="$PWD:$PWD/packages/taiko-application/src:$PWD/packages/python-memory-runtime"
export DA2_SLIM_TEST_DSN="host=${DA2_TEST_SOCKET:?} port=${DA2_TEST_PORT:?} dbname=${DA2_TEST_DB:?} user=da2_admin"
unshare -n bash -ec 'ip link set lo up && exec "$@"' -- python -B -m pytest \
  -p no:cacheprovider -q -rs --tb=short --show-capture=no \
  tests/da2/test_growth_postgres.py tests/da2/test_makina_*.py
```

其他 PG 组替换最后的用例列表，各自新建并删除测试库。预检、保护回退、备份恢复和正式登录探针会自行创建并移除完整临时实例，应按各自报告单独运行。最终停掉由本次实验创建的临时实例，确认进程退出后清理自己的临时目录。
