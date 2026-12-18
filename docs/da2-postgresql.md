# Bot #33 和 Viewer #61 PostgreSQL 离线演练

[当前状态](da2-status.md) · [分库清单](da2-shards.md)

## 边界与版本

Bot 分支的 da2/db.py 负责唯一公共 Schema 模板、迁移校验和与事务。域内 SQL 按 foundation.sql、域名.sql、域名_003.sql 起的编号顺序执行。已用过的版本不得修改。每域独立版本表、运行编号和 owner、loader、app 角色。运行号唯一对应域、来源系统、快照、映射版本与 Schema 版本。再次使用同一水位会复查已导入分区，变更内容必须建立新水位。每个迁移进程串行使用一条专用连接，不共享应用池。应用正式连接预算与生产拓扑待决定。

当前仅支持独立实验实例。启动连接必须核对数据库名、用户、数据目录和禁用 TCP。管理员只用于实验实例安装和模拟角色，应用权限检查在事务内 SET LOCAL ROLE。上线前必须使用无管理员权限的独立登录和受管密钥，不能复用实验账号。旧 JSON、SQLite 和 MySQL 仅作为显式离线输入，线上没有启用双写、回退或开关。

## 复现

使用具备 Bot 测试依赖的 Python 3.11 环境，并安装 da2/requirements.txt。下面从 Bot 仓库根目录用普通非 root 用户操作，要求 PostgreSQL 16 的 bin 目录已在 PATH。新建私有目录，仅限合成数据。

```bash
export TZ=Asia/Shanghai
export PYTHONPATH="$PWD:$VIEWER_ROOT/taiko_viewer/scripts"
export DA2_TEST_SOCKET="$(mktemp -d)"
export DA2_TEST_PORT=54719 DA2_TEST_DB=da2_wave1_test TAIKO_ALLOW_TEST_DB_MUTATION=1
export DA2_PG_BIN="$(pg_config --bindir)"
initdb -U da2_admin -D "$DA2_TEST_SOCKET/db" -A trust -E UTF8 --no-locale
pg_ctl -D "$DA2_TEST_SOCKET/db" -l "$DA2_TEST_SOCKET/log" -o "-k $DA2_TEST_SOCKET -p $DA2_TEST_PORT -c listen_addresses=''" start
createdb -h "$DA2_TEST_SOCKET" -p "$DA2_TEST_PORT" -U da2_admin "$DA2_TEST_DB"
python3 -m da2.bootstrap
python3 -m pytest -q tests/da2 "$VIEWER_ROOT/taiko_viewer/tests/test_da2_identity.py" "$VIEWER_ROOT/taiko_viewer/tests/test_da2_mapping.py"
python3 -m da2.replay "$SYNTHETIC_USERDATA" "$DA2_TEST_SOCKET/counts"
python3 tests/da2/rehearsal.py "$DA2_TEST_SOCKET/counts"
python3 tests/da2/restore.py
pg_ctl -D "$DA2_TEST_SOCKET/db" stop
```

VIEWER_ROOT 指向 Viewer 迁移分支根目录，SYNTHETIC_USERDATA 是单独准备的合成目录。replay 单独执行只读逐源对照，第二参数可省略，指定时仅输出排序后的计数向量。rehearsal 根据该向量重建合成输入。restore 仅对私有实验库进行逻辑备份，在同一实例内新建库并逐表比较，绝不覆盖已有库。

## 导入及隔离

- 在实验库运行中用 `python3 -m da2 publication SNAPSHOT DIRECTORY` 导入合成 userdata。使用 score、identity 或 product 替换 publication 可加载相应的 SQL 行导出集。表名清单分别在 da2/relations.py 的 SCORE_SQL 与 Viewer 的 da2_identity 包。Viewer 详见其 docs/da2-postgresql.md。仅接受不变的离线目录。返回 2 表示存在未验证分区，不能切换。
- 成绩来源为清点目录的并集。保留文件键、原始字节、文件时间、提交序列、父键状态、请求和依赖摘要。提交下的每次引用是独立观察，以来源、版本、序号唯一。0 为当前，历史按文件名时间或 mtime、文件名排序。重复素材只在同来源内去重。谱面计数列加缺失位图，额外字段、profile、achievement、dojo 保存有类型的节点。当前和历史均可从关系行重建。合并只记录已知依赖及其顺序。无头、缺父、非标准、墓碑及无引用材料均不激活。
- 通过 da2.shards.export_shard 读取离线备份，再调用 da2.relations.import_shard。练习证据进入 score 域，推荐进入 portfolio 域。分区按来源区分，空库也登记。SQL 行导出使用一表一事务，成绩和分库使用一来源一事务，COPY 在分区内分批输送。超大单个来源仍需内存压测。
- 预期摘要覆盖表名、类型、长度和行摘要多重集，序号是行的一部分。提交前从 PG 再读。摘要和计数成功只证明搬运一致，源缺口仍登记 difference 并隔离。在同一快照内可恢复已回滚的事务。必要时用 da2.evidence.export_partition 生成带元信息和标量类型的私有导出，拒绝覆盖、漏表及未验证分区。
- 发件箱、收件箱与业务变更同事务。发送前 claim 将状态改成 unknown，提交之后才可执行外部效果。没有回执不能重派。消费按生产者、聚合键、序列、操作 ID 和摘要去重。尚未接入外部投递方。全部生产写入、切换和旧权限撤销仍关闭。

## Wave 1.1–1.3 的运行入口

两仓须使用同一迁移分支。首次安装时用 `python3 -m da2.bootstrap` 依次建立 Bot、Viewer 和授权契约。重跑会核对迁移历史。跨域函数由统一安装入口管理。运行服务只使用域应用角色。实验连接仍通过受限实例的管理员模拟角色，尚不能直接投产。

### 真实载荷的隔离验证

仅用单独的 `da2_offline_test` 集群、私有 Unix socket 和 peer 身份验证。不要对真实载荷使用前述合成环境的 trust 配置。以下命令只接受获准读取的独立数据范围。原始载荷始终留在受限实例中。

```sh
export TZ=Asia/Shanghai
python3 -m da2.payload "$OFFLINE_USERDATA" "$SNAPSHOT" --workers 3
python3 -m da2.verify_payload "$SOURCE_RUN" "$SOURCES"
python3 -m da2.score_evidence "$SOURCE_RUN" --backups "$BACKUPS" --archive "$ARCHIVE"
python3 -m da2.partition_report "$SOURCE_RUN" "$PRIVATE_NEW_CSV"
python3 -m da2.deletion_replay "$SOURCE_RUN"
```

从导入结果取 SOURCE_RUN 和来源数 SOURCES。每来源单独提交，COPY 遇到行级安全策略时先写事务临时表，再按权限插入目标。导入返回 2 时查失败和水位变化。对已物化且标记变化的来源单独执行 `python3 -m da2.delta "$OFFLINE_USERDATA" "$SOURCE_RUN" "$NEW_SNAPSHOT"`。保留旧分区及差异，不合并两次计数。新出现或消失的来源需要重新清点。已安装更高版本时使用新水位和运行号，不能续写旧版本的迁移运行。

分区报告使用随机密钥生成的一次性 HMAC 代号，按分区报告状态、行数、摘要、逻辑字节及异常分类。汇总根摘要以分区键按 C 排序，逐行对原分区键、行数、摘要做制表符连接并加 LF，再累计 SHA-256。私有报告代号不参与根摘要。删除包分别核对原文和可用清单，独立回放，不能提升为业务数据。

用全新 UUID 设置 TAIKO_DA2_RUN_ID，执行 `python3 -m da2.check_business "$SOURCE_RUN" --activate-verified` 显式提升全部已验证且有正式 head 的分区，并在不存在的成绩目录下核对提交清单、当前及每份历史。省略开关时只检验先前提升的批次。详情见 [Score 接入](da2-runtime-score.md) 和 [成长接入](da2-growth.md)。

### 计算与控制

`da2.catalog.seed` 接收五份核心输入和三份可选输入的不可变字节，建立曲库及逐项索引。原五份输入决定既有目录版本，另三份各自校验摘要。控制域 `da2.control.seed` 固定运行内推荐策略、预计算延迟和本地同步目标。计算域 `da2.compute.seed` 接收定位键与格式、原始字节，校验结构索引头尾和行数后按顺序入库。定位键是原绝对路径的摘要，切换环境需保持逻辑路径统一。运行时不打开这些业务文件。策略、材料或规则更新使用新运行，不覆盖已冻结输入。

在合成测试库设置应用依赖路径，用 `python3 tests/da2/cold_worker.py "$PUBLIC_CATALOG"` 对照两个冷启动解释器的 R3 候选顺序。输入为真实公开曲库、合成 TJA 和合成分数。该用例不访问真实玩家或在线采集，也不能替代真实推荐、分库、模型版本及反馈一致性验收。
