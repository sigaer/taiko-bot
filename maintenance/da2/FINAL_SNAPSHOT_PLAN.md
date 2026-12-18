# 独立水位和封存

2026-12-14 上海时间，已停写的本地路径按域读取。每轮依次执行独立的 MySQL 一致性只读事务和多个文件扫描。两轮所有文件域及 88 张表内容摘要相同。第一轮于 15:22:27 完成末端进程检查；第二轮文件于 15:23:39 扫完，末端进程检查命中隔离 Viewer 构建的 shell，返回 HOLD。保留该失败，另作后验检查。没有取得跨主机全局快照。详见私有执行包 WATERMARKS.json，禁止将分批时间折算成同一时点。

## 采集边界

|域|来源版本、水位键及跨域事件|未决或隔离处理|
|---|---|---|
|Score|R/userdata 当前、历史、.taiko-publications、.manual_deleted，MySQL 生命周期，版本为 head commitId、sequence、父引用和逐件摘要，关联同步/删除/合并|pending 或漂移即停。最后 current 文件 15:13:04.488，最后 committed.json 15:13:04.472，均为文件时间。缺父链保留原证据|
|Portfolio|P/player-*.sqlite3，序列、批次、事件、首投和重投 ID|不能从旧 head 推算新投递。符号链接指向的模型制品另验|
|Practice|.taiko-publications/*/practice-evidence.sqlite3，publication、sequence、watch、receipt、chart|缺谱面或跨源回执单独核对|
|Makina|storage/makina/growth.sqlite3、展示回执和 Hiroba 观察，账本序号、奖励、消费、周预算|未确认投递不得补奖|
|Identity|MySQL 绑定、账号、外部身份、撤销、服务授权及 token 的版本，Bot 主体另验|共同身份只作证据。无明确权属不得开权限|
|Product|目标、测量、游标、配额、同步日志与回执，关联请求和 score revision|未送达、未知效果及回执缺失隔离|
|Catalog|R/songs、别名、标题、ESE、资源清单、外部版本和发布事件|曲库文件已有摘要。素材、对象存储、Viewer 关系及远端仍需独立封存|
|Rating|定数、谱面、模型版本、校准输入、地区规则及批准事件|与 Catalog 分开取证，不能沿用旧模型摘要|
|Compute|计算版本、日测、输入 revision、分析制品和租约|须关联成绩与评分水位，缓存不能补权威数据|
|Community|论坛主题、楼层、通知、关注、举报、反馈和工单|核用户与删除/屏蔽状态，不公开正文|
|UGC|谱面、标签、投票、提示、审核日志|按键核对歌曲版本、用户及审核事件|
|Annual|年度任务、准入、分享、海报、Beta 及临时产物|核租约、过期、失败与缺账号。不能把 failed 当在途或重发|
|Admin|管理操作、访问汇总、导入游标、站内统计、备份清单|关联源日志 inode/offset，冻结时不要按到达时间截断|
|Control|独立 switch.db 及 WAL/SHM、共享命令、白名单、配置版本和密钥引用|共享范围未闭合。凭据正文不进业务库或交付包|
|Worker|systemd、在途作业、任务游标、租约 epoch、inbox/outbox 及回调最后确认|主机快照和队列分开核；无队列证据时记 unknown|

## 可复核格式

执行包入口 seal 在 dry-run 只说明范围。在已停机且挂载只读时，加 --apply 也只读源，向 stdout 发聚合 JSONL。私有输出用 umask 077 独占保存。文件按目录排序，哈希绝对路径、零字节及每件 SHA-256，核文件 inode、长度、mtime，跳过并计数符号链接。Operations 排除两组历史备份。SQLite 不用驱动打开在线原件，先封存侧文件和主文件。只有副本可做 WAL 恢复及 integrity_check。MySQL 8.0.24 全 InnoDB，REPEATABLE READ + WITH CONSISTENT SNAPSHOT, READ ONLY，表列顺序与每行 Python repr 的 SHA-256 排序后再做摘要，记录 Python/驱动版本。禁止 DDL 并发。GTID OFF，不能伪造 GTID，生产切换还须内审 binlog 文件和位置。

正式 snapshot.watermarks 是 JSON 对象，含 window 和以 15 个域名为键的 domains。每项写 started、ended（带时区）、source_version、mapping_version、cursor、files_sha256、db_sha256、events_sha256、isolation_sha256、rows、inflight、unknown、quarantined。纯文件或纯 DB 域对不适用的清单保存带理由的签字记录并哈希。无证据用 null，只能留预备记录；不得填零或借用其它域的摘要通过校验。冻结以后才可开始采集，全部完成后再次检查来源。保留原材料、采集版本、工作表和异常记录在私有区。

15:51:26 再次完整采集和末端进程检查通过，复核第一轮与此次八组文件及所有表的分域摘要一致。中间轮次的 HOLD 保留。只证明已覆盖的材料在读取时一致，不排除中间发生过写入或远端存在未决操作。

本轮 MySQL 88 表复核以 cut-6.jsonl 中的独立来源水位为准。17:25:06 与 17:26:18 为重读时间。不能将 MySQL 时间作为成绩历史、推荐、练习、Makina、文件或回调的统一时刻。详见 FINAL_DELTA_PLAN.md。
