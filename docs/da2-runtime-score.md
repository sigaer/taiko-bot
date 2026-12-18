# Score 隔离运行与单分区提升

本轮运行入口使用 `TAIKO_DA2_RUN_ID`。未设置时保持现有部署选择。变量存在时只连接 `da2.db.laboratory()` 校验通过的隔离 PostgreSQL。空值、非法 UUID、未激活的 run、缺表或数据库故障均中止该操作。生产服务、上游凭据和外部请求不在此演练范围内。

先安装 Score、Principal、Catalog、Control、Growth、Viewer Identity 与 Product 的版本化迁移，再安装跨域 contracts。用 `da2.runtime.activate` 分别准备同一 UUID 的业务运行批次，使用 `da2.catalog.seed`、`da2.control.seed` 和 Growth 规则快照准备业务依赖。合成测试中的输入构造见 `tests/da2/test_runtime_score.py`。日常运行无需连接迁移前的数据库。

## 提升

在隔离实例中，按迁移报告中的分区键逐个运行以下命令。只传入批次和分区键，无需明文账号。

```sh
python -m da2.runtime_score_import --source-run "$SOURCE_RUN" --runtime-run "$TAIKO_DA2_RUN_ID" --key "$PARTITION_KEY"
```

输入必须是已验证、有正式 head 的独立 Score 分区，计数和散列匹配且无差异。提升持有与实时成绩 Writer 相同的 PostgreSQL 事务锁，复制关系行后按原导入规则重新计算目标摘要。匹配后原子提交分区和 `score.promotion` 回执。相同输入重试保留提升后新增的提交。已被其他来源占用的分区、缺失 head、隔离分区均拒绝。未提升旧文件不会被查询或自动采纳。原始迁移批次保留不变，旧观察不触发奖励或分发。

## 业务路径

- PublicationStore、ScoreReadView 和 ScoreRepository 在同一租约内读取结构化成绩与历史。原始字节仅供校验和传输，读取会校验长度及 SHA-256。提交、来源、观察、合并输入、墓碑、head 和发布事件同事务持久化。
- `taiko_store.bridge` 在 ready 消息中声明 `storage=postgres`。上传者通过 put、remove、publish 提交，收到 published 前已提交事务。read-object 按 key 和 offset 分片，每片最多 1 MiB。读取本会话暂存内容时传入 `staged=true`。接收方需核对字节数、偏移和全量 SHA-256。
- 多槽位绑定由 Principal 写入，Score 通过只读视图复核当前实账号。虚拟槽位不能签发 Token。令牌只存摘要和掩码，刷新在成绩独占租约内再次验证。每日测量按账号、模型命名空间及本地日期保存，成绩并发和日测量锁使用不同键。
- 账号同步先核验 Viewer 已提交回执和当前绑定。Viewer 负责冷却、日志和回执。私有 Source CLI 还支持会话或开发者凭据与账号归属，以及已批准的开发者应用。外部采集前独立提交 unknown 状态，失败或结果未知时同一操作号禁止再次采集。须核查后续状态，不能按超时自动重放。

## 验证和限制

在专用测试集群上安装两个项目的迁移并设置实验数据库变量。将 `VIEWER_ROOT` 指向 Viewer 工作树的 `taiko_viewer` 目录。跨域撤销用例会导入其中的 IdentityRepository。

```sh
export PYTHONPATH="$PWD:$VIEWER_ROOT/scripts:$PWD/packages/taiko-application/src:$PWD/packages/python-memory-runtime:${PYTHONPATH:-}"
python -m pytest -q tests/da2/test_runtime_score.py tests/da2/test_postgres.py
```

测试禁止 MySQL、SQLite 和网络调用。合成采集仅替换上游，保留真实业务 Writer、授权和 PostgreSQL 事务。Viewer 联调使用 `tests/da2/runtime_score_worker.py` 的受控采集。此套测试不证明真实离线全量导入、生产授权或生产切换。

隔离模式禁止访问实际 Wahlap、Hiroba 和生产秘密。私有 Source CLI 当前拒绝 service grant、Hiroba 在线同步和带图请求。旧文件备份、清理、恢复与旧目录采纳禁用。历史删除包保留在独立的迁移审计流程，尚无在线恢复批准。

## 只核验当前成绩

完整分区提升要求可用的正式提交及完整历史。对于缺失历史父引用或没有 head 的来源，可单独核对当前成绩。原始分区的隔离状态保持不变。

```sh
python -m da2.verify_current "$SOURCE_RUN" --delta "$DELTA_RUN" --expected-sources 2068
```

此命令在单一可重复读、只读事务中执行。没有水位变动时省略 `--delta`。有变动时只接受与原批次水位差异一一对应、来源系统和映射版本一致的增量。未提供增量的变动来源保持排除。输出只含汇总、类别、排除原因和总摘要。根摘要按分区键的 C 排序，依次拼接分区键、类别、当前原文 SHA-256 和字节数，字段用制表符分隔，行尾使用 LF。

| 结果 | 判定 |
| --- | --- |
| verified | 分区通过完整校验，再对当前投影、正式 head、提交清单和对象逐一核对 |
| managed_current_only | 当前证据完整，缺父或其他限制仍影响历史 |
| headless | 只有独立的当前观察和同摘要的原始材料，无可疑残留提交 |
| excluded | 水位、当前结构、摘要、删除或其他证据不足，不能读取该来源 |

三种可信当前都要求原文字节数及 SHA-256 一致，并用关系行重建成绩后逐字段对照原始文档。删除判断同时使用删除包登记键和包内根级当前文件名，包括没有清单的包。两种键只参与排除，均不能据此恢复历史或建立身份关系。任何待核对当前都不能从同一来源的最新历史、孤立对象或删除包中推算出来。

### 独立只读应用演练

以下命令需要全新的业务运行 UUID。不要复用接收更新、签发令牌或包含正式 Publication 的运行批次。

```sh
export TAIKO_DA2_RUN_ID="$NEW_CURRENT_RUN"
python -m da2.runtime_current_import "$SOURCE_RUN" --delta "$DELTA_RUN" --expected-sources 2068 --activate
python -m da2.runtime_current_import "$SOURCE_RUN" --delta "$DELTA_RUN" --expected-sources 2068
```

第一次执行显式安装 Score 迁移并激活独立批次。每个来源在单独事务中只复制当前观察及其原始材料、谱面和属性行。保留原始观察版本，不制造 head、提交或历史，不生成奖励与同步事件。提交前核对投影行数和摘要并写入 `score.promotion` 和 `score.current_seal`。中断后原命令可重跑，相符的回执不会再次提升。省略 `--activate` 仅复核。应用角色用 `ScoreRepository.current` 独立重读当前结构，核对原始字节、摘要与历史缺席。两次结果均应与初次核验的可信数量、排除分类及总摘要一致。

业务调用使用既有绑定授权。原生查询在读取前及交付前核对绑定，查询当前成绩不需要加载历史清单。已封存的来源禁止历史查询、合并、变更与测量回填。专用只读批次的 Writer 也不能把被排除的账号作为新来源写入。正常可写批次的当前删除墓碑会阻止重新采集，保留显式令牌撤销能力。

独立桥在只读来源返回 `storage=postgres`、`view=null` 和 `currentOnly`，包含当前 SHA-256、字节数、mtime 和 ctime。`read-object` 只允许 current，`read-daily` 返回请求命名空间的已授权测量，当前只读来源及已删除来源的 days 为空。桥不授予额外账号权限。

### 自部署客户端和凭据边界

开启隔离运行后，客户端 API 和 NoneBot 启动钩子都跳过本地 SQLite 建表与业务 JSON 初始化。客户端不加载部署目录的 `.env`，也不使用默认线上 Viewer 地址或自动启动资源同步。成绩及历史仍使用 Viewer 正式私有接口，每次请求都传递调用者自己的 Bearer，中心撤销后不再交付之前返回的内容。本地成绩写入继续返回 410。用合成 Viewer 响应验证该路径时运行 `python -m pytest -q tests/test_private_local_api.py`，将 `TAIKO_BOT_ROOT` 指向独立的测试目录。

客户端本地 Hiroba 密码和归属查询均不能连接旧 SQLite。凭据归属、在线同步及客户端猜图记录仍缺少相应的离线服务连接，不能当作已迁移。客户端本地猜图接口在此模式下返回 503。

上传前若存在尚未保全的有效当前成绩，首次刷新会先生成独立的完整基线，再记录增量。原始字节、原有历史和基线摘要均可核查。损坏的历史文件不能充当完整基线。损坏的旧当前 JSON 不可覆盖，Token 刷新会失败且不会记录成功使用。PostgreSQL 拒绝提交损坏的当前成绩，保留上次成功的 Publication。
