# PostgreSQL 生产准备与容量决策

**HOLD，尚未创建生产实例。** 2026-12-14 盘点范围仅限主机资源、Taiko 代码及己方服务。选择一套 Taiko 独占的 PostgreSQL 16 实例，数据库 taiko_da2，Bot / Viewer 分域授权。没有连接 YumuBot，禁止读取它的凭据。OurTaiko 保留 API 客户端，拒绝数据库依赖。

## 部署决策

|项目|现场证据和选择|
|---|---|
|主机|8 vCPU，约 30 GiB RAM，初查可用约 13 GiB，swap 已使用约 9.5 GiB。systemd CPUQuota 300%，MemoryHigh 4G、MemoryMax 6G、TasksMax 256。shared_buffers 1GB，work_mem 4MB，限制并行和临时文件。需以实际峰值再核 IO、OOM、交换和磁盘延迟|
|介质|根卷 315 GiB，复查余约 30 GiB。/data/disk 为同机独立 ext4 卷 118 GiB，余约 36 GiB。既有 Score 实验目录约 31 GiB，本轮实验目录约 11 GiB，含索引和 WAL，合计不能当作精确生产体积。指定 /data/disk/taiko-da2/main，要求独占可用空间至少 64 GiB，建议 96 GiB 以上。现状不满足。完整导入、建索引、WAL 堆积与恢复压测后上调，不删除旧库腾空间|
|版本|本地实验仅用 16.2 验证主版本。正式使用受支持并打补丁的 16.x，安装前核实系统发行版与签名包源、锁定准确版本和散列。现有软件源与系统代号不一致，未安装正式服务和 pgBackRest。不得拿实验二进制、测试 DSN 或数据目录投产|
|拓扑|一次 PITR 可以还原相互依赖的身份、成绩、投递、回执、授权和账本。204 条跨域投递已在同库核实。分成两实例可隔离故障和重维护，但同机仍共享磁盘与内存，需双份 WAL、备份、连接管理和一致性恢复点，当前无容量证据支持。单实例故障会同时影响两端，需异机恢复演练|
|连接|本机 Unix /run/taiko-da2-pg，55432，禁 TCP。112 上限，超级用户和普通预留各 4。Bot 16，Viewer 32（八域各 4），Worker 12，Sync 8，Timer 4。共 72，普通余量 32。多副本共享限额，包含侧车。实测实验配置余量 25，72 会话、27 允许、20 拒绝、5 饱和检查，无锁等待或死锁|

## 授权与配置

1. 生产资源创建需独立授权。production/ 为模板，不能整体复制上线。准备独占 taiko-pg 操作系统用户、taiko-db 组、独立挂载、日志和锁目录。确认凭据目录和 socket 权限。以 taiko-pg 本机 peer 管理角色 taiko_db_admin 初始化干净的 UTF8 数据库，启用校验和。禁止自动启动发行版默认集群。配置 archive-configured 前先核异机配置、路径和服务身份。
2. da2.bootstrap.prepare 在专属管理连接按依赖安装 15 个 schema，业务域与 schema 非一一对应。Practice 使用 portfolio 和 growth，Makina 使用 growth，Worker 按职责取域。da2.db.install 为各域分离 NOLOGIN owner、loader、app。撤销 PUBLIC 创建、连接与临时权限，TEMP 仅给 loader。da2.ops.access.provision 一次性创建五个 NOINHERIT 登录，禁止超级权限、建库、复制和 RLS 绕过。按 BUDGET 严格 SET LOCAL ROLE，核 run、schema 版本、已验分区。禁止 app 访问归档、配权或导入。跨域通过批准的接口与回执。验收连接强制只读，生产写模式尚未实现。
3. da2.ops.vault.enroll 只允许首次登记在核对过的独占目标。每个服务独立随机口令，通过管道用 systemd-creds 加密到空的 /etc/credstore.encrypted/taiko-da2，库端仅收 SCRAM 校验值。LoadCredentialEncrypted 逐 unit 解密，拒绝路径替换、跨身份、硬链或宽权限。禁止 argv、环境文件和日志保存明文。管理 peer 与 root 写密文需要受控登记进程，隔离测试用临时 peer 映射，生产不允许照搬。异机恢复以新主机密钥重新登记，备份解密密钥独立离线托管。轮换先封流排空，禁止旧登录，核销旧连接，原子换密文和校验值，逐角色验收后撤旧密文。失败保留封闭。
4. production/taiko-da2-check@.service 用于 bot、worker、sync、timer，Viewer 用 viewer.env.example 和 Node 的 acceptanceTarget。只允许专用服务账户、锁定版本和受审 run。空白测试 fixture 禁止投产。模板未落入 /etc。监控执行 python3 -m da2.ops.watch --scope taiko-full --dry-run metrics，获准后以 taiko-pg 在本地执行 --apply，每分钟收集聚合。连接达到 84、阻塞、事务超 30 秒、归档失败或待归档至少 2 段、可用低于 20% 触发非零退出。另监控备份年龄、WAL 延迟、池超时、重复事件、队列滞后和 HTTP 5xx。告警接收链、恢复通知和断网演练仍未接通。

## 恢复链与资源缺口

未发现已授权的 Taiko 异机私有备份仓、挂载或 WAL 归档设施。现有公开资源 OSS 不适于保存业务快照。同机副盘不计异机备份。申请独立加密仓初始至少 160 GiB，允许受限备份账号写入并有独立恢复权限和防删除快照。另需临时独立恢复主机或可用隔离 VM 和足量磁盘。按实测全备体积、两代全备加创建中一代、增量和峰值 WAL 调整。非数据库私有对象另计。

- production/pgbackrest.conf.example 是未启用的远端 POSIX 模板。绑定主机指纹、限权 SSH、加密卷与独立保管的恢复密钥。验证归档目录、备份用户与恢复用户，建立 stanza，执行 check，首个 full 后确认归档跨越备份停止 LSN。每周 full、每日 diff、持续 archive-push，至少保留两个完整可恢复世代。验证损坏恢复前不做过期删除。
- 在无业务流量的另一台机器，核系统标识、时间线、校验和与备份标识。选空目录，用同版本 pgBackRest restore 指定 set、目标时间或 LSN、target-action=pause，archive-get 回放，网络与出站隔离。核暂停位置、目标前后哨兵和 15 域分区摘要、身份隔离与回执。记录恢复耗时、数据损失上界、WAL 缺段与归档滞后，再清晰指定唯一主库。禁止原库和恢复库同时可写。
- 已执行同机合成 PITR，源 3 行、目标 2 行，归档错误 0。没有取得异机 RPO、RTO 或正式恢复证据。
