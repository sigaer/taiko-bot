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

在专用测试集群、已安装两个项目迁移并设置实验数据库变量的环境运行 `python -m pytest -q tests/da2/test_runtime_score.py`。测试禁止 MySQL、SQLite 和网络调用。合成采集仅替换上游，保留真实业务 Writer、授权和 PostgreSQL 事务。Viewer 联调使用 `tests/da2/runtime_score_worker.py` 的受控采集。此套测试不证明真实离线全量导入、生产授权或生产切换。

隔离模式禁止访问实际 Wahlap、Hiroba 和生产秘密。私有 Source CLI 当前拒绝 service grant、Hiroba 在线同步和带图请求。旧文件备份、清理、恢复与旧目录采纳禁用。历史删除包保留在独立的迁移审计流程，尚无在线恢复批准。
