# 末次差量与业务重建

**当前数据只进入隔离 PostgreSQL。** 原批次见 docs/da2-status.md。已有 13:58:15 与 14:31:55 的分库/首投证据仅用于对照。最后一次停机采集的来源集合独立计算，限制性首投证据不单独触发事件。投产需要通过所有域，现有 rehearsal 数据库禁止直接提升。

## 导入协议

1. 每个来源登记 source_system、source_snapshot、mapping_version、schema_version。固定同一 run_id 和 partition_key。检查输入版本、列型、行数和摘要。MySQL 按主键顺序、字符集、时区及精度导出，含删除、空表、授权与撤销，优先用快照差异核对缺失，不能仅按 updated_at。
2. da2/engine.py 在同一事务锁定分区，COPY 后独立读回并计算类型化摘要。已存在 actual_hash 时只复核。输入改变生成新水位，不能修改原分区。校验失败回滚分区并隔离；中断后按相同不可变清单运行，先比对检查点。跨批运行时按 producer、operation_id、业务键和请求摘要去重，重复同键同摘要返回已知回执，同键异摘要、跳号、撤销冲突和未确认外部效果必须阻断。将业务状态和 inbox/outbox 在所属域事务提交。
3. 先建立身份、删除、撤销及可信来源，再还原曲库、评分、计算输入和成绩。核 head、历史序、旧别名、合并依赖、日测、删除包。按成绩版本重建推荐批次、练习、Makina；对账推荐投递→练习观察→账本，核余额、权益、消费和周预算。重建社区审核、年度分享、管理游标，最后恢复调度和外部同步。禁用重放时的消息、外部请求、重新采分和奖励。
4. 各域发布候选用新 runtime ID。原件和归档只用于证据。不把未知身份关联给账号，不让归档读取恢复 token、分享、OIDC、绑定或业务写权。应用冷启动必须在旧路径不可见且旧数据库不可连的环境下验证。

## 本轮可复核结果

- Score 基线 1ac3fe7c-0662-4fc5-99df-3db7753a4903 和原修正 5ab48447-800a-44cc-a971-739817b192fe。专用离线实例运行 `python3 -m da2.ops.final_score --scope taiko-full --dry-run` 后，--apply 只写该实验库。2,068 个来源、2,054 未变、14 个变化、42 个删除包无变化。run 9718e49e-f011-4b42-8d6c-5c48d4d647ce，读回差异 0。独立复核 14 个当前均有效；14 个历史缺父，4 个在先前批次找到候选，尚未补链。整组仍隔离。未重复导入未变化的来源。
- 推荐、练习、成长用 da2.capture_sqlite.capture 复制只读 115、111、1 个无侧文件的分库到私有窗口实验目录。新空实例按同一密封集执行 da2.import_growth 的 growth、practice、portfolio，进行一次全量重建以复核最终状态。独立实验实例与旧离线 run 不合并。生产不得重新消费这些投递。详细统计见执行报告。
- Viewer 的 viewer-cut 只用既有 FIELDS 白名单，在内存按批次生成 HMAC 标识，保留受限投影供断点恢复，之后复查 88 张表摘要。15:29:14–15:29:15 的受限 28 表共 22,630 行，Identity 5,381、Product 2,514、Community 1,426、UGC 5,721、Annual 6,183、Admin 1,405。36 组关系核验 16,631 次，3 名参与者及 9 条事件无本批账号。403 份同步回执没有悬空日志。587 个共同来源中 16 个佐证、571 个待核、按已查规则冲突 0。未合并真实账号。其余 60 张表和完整业务列仍需适配。
- Control 从独立 switch.db、WAL、SHM 原样复制的私有副本恢复并通过 integrity_check，29 项开关投影已验证。无白名单授权、无实际共享去重或路由接管，使用空白名单拒绝授权。不能拿共享库的其它游戏行充数。

## 正式放行输入

delta.reconciliation 须有 window、snapshot_sha256（snapshot.watermarks 原始字节）和完整 domains。各域 inserted、already_verified、quarantined 覆盖所有源记录且隔离数与水位一致。expected_sha256、readback_sha256、partitions_sha256 绑定逐分区清单。differences、unknown、duplicate_effects、dangling、unverified_partitions 必须全为 0。审核人独立核对隔离视图和业务平衡，聚合校验不能替代业务验收。
