# PostgreSQL 生产准备与容量决策

**实例在线，应用隔离中。** 2026-12-14 上海时间。Owner 接受单机故障风险，异机资源不在部署前置条件中。生产恢复继续受完整性、权限、冷启动和旧存储隔离验收约束。

## 部署决策

|项目|现场证据和选择|
|---|---|
|主机|8 vCPU，约 30 GiB RAM，初查可用约 13 GiB，swap 已使用约 9.5 GiB。systemd CPUQuota 300%，MemoryHigh 4G、MemoryMax 6G、TasksMax 256。shared_buffers 1GB，work_mem 4MB，限制并行和临时文件。需以实际峰值再核 IO、OOM、交换和磁盘延迟|
|介质|迁移前 Owner 确认约 70 GB 可用。优先使用现有 /data/disk/taiko-da2/main 独立目录和服务身份。按目标卷实际余量、实测分区峰值、临时查询与 WAL 积压动态检查，根卷和副盘不能合并当连续空闲。详见 STORAGE_FOOTPRINT.md。容量不阻断适配与隔离验证，不采购或扩容|
|版本|16.16，校验 PGDG 签名与源码 SHA-256 后独立安装于 /opt/taiko-pg/16.16。源码 9d5cd8633043b75740d5d59749c6b7365e6aeb53c47098b1a5e80bb18f87881a。未替换系统其他数据库。|
|拓扑|Bot、Viewer 和 Worker 共用独立 Taiko 实例。身份、成绩、投递和账本可恢复到同一时间线。两套同机实例仍共享故障域，还需要协调两条 WAL 时间线。YumuBot 独立。OurTaiko 继续经 API。|
|连接|本机 Unix /run/taiko-da2-pg，55432，禁 TCP。112 上限，超级用户和普通预留各 4。Bot 16，Viewer 32（八域各 4），Worker 12，Sync 8，Timer 4。共 72，普通余量 32。多副本共享限额，包含侧车。实测实验配置余量 25，72 会话、27 允许、20 拒绝、5 饱和检查，无锁等待或死锁|

## 实例和登录

- taiko-da2-pg.service 使用 taiko-pg，检查副盘挂载和 UUID，数据校验和开启。仅允该系统用户通过 peer 以 taiko_db_admin 连接 taiko_da2。运行时 HBA 对应 pg_hba.bootstrap。根用户直连被拒，五个服务角色均为 NOLOGIN 且默认只读。未启用主库自动启动，重启时缺盘会保持关闭。主机原挂载配置仍需单独核实。
- 15 个域分别有 NOLOGIN owner、loader、app。业务账号不能继承 owner 或 loader。五份 SCRAM 凭据由 systemd-creds 用本机密钥加密保管，服务按名称单独解密。不要将凭据、主机密钥或连接串写入仓库、包或日志。
- 生产只读连接固定 TAIKO_DA2_MODE=production，通过 /etc/taiko-da2/instance.env 校验实例标识。受验收的运行批次另从 accepted-run.env 提供。实际未创建运行批次，未安装业务启动覆盖。测试连接参数、错误实例、混用账号和未验证分区均拒绝。Worker 的只读 socket 模板独立认证 Viewer UID，不传递 Worker 密码。写入式同步子进程仍关闭。
- da2.ops.schema 默认仅用于空库维护。已存在受控 Viewer 导入时，--loader-only 仅允许四类输入批次。出现运行批次即拒绝。不得重跑初始化。维护脚本使用明确的 scope 和实例标识，先 dry-run。后续版本必须核对现有 schema_history 摘要及数据兼容性。

## 同机恢复与保留

**Owner 已接受整机或物理磁盘损坏可能导致数据不可恢复的风险。** 本方案只提供同机恢复，没有异机灾备能力。系统配置、加密凭据、本机密钥和数据库外材料不在物理基线中。没有购买资源或接入外部存储。

|对象|实施规则|
|---|---|
|数据|/data/disk/taiko-da2/main。主库不存放恢复副本。|
|基础备份|/var/lib/taiko-da2-backup，0700，current.json 指向一份通过验证的压缩基线。单份上限 8 GiB，7 GiB 告警。替换期间短暂保留上一份，验证失败保留原指针和现场。|
|WAL|/var/lib/taiko-da2-wal，0700。归档超时 30 分钟，写满 16 MiB 或主动切段时提前归档。每段和标记文件均使用 gzip 级别 1 并加上 .gz 后缀，写入时解压核验 SHA-256。每 15 分钟查一次，距上次验证 24 小时或压缩归档达到 3 GiB 就轮换，恢复窗口从现用基线的一致点到最新连续归档，实际长度随负载变化。只回收同一时间线、早于新基线起始段的旧段及对应 .backup 记录。|
|告警|taiko-da2-watch.timer 每分钟采样。归档 4 GiB、根卷剩余不足 10 GiB、数据卷空闲低于 20%、备份超过 26 小时、归档异常或积压、阻塞及长事务触发失败状态与本机 journal 告警。没有外发通知。|
|硬限制|归档目录 6 GiB 或根卷空闲低于 5 GiB 时拒绝新增归档，PostgreSQL 会在 pg_wal 留存待重试段。该上限不能限制 pg_wal。此时立即暂停新导入，检查两卷、最近成功归档、失败现场及主库压力，恢复归档并验证连续性，禁止手删必要 WAL。|

以上阈值是本机轮换和报警参数。真实全量导入按批复测，单份超限先优化压缩或批次。两只定时器随主库启动。每次轮换执行 pg_verifybackup，在隔离网络和独立目录恢复到全备后创建的命名恢复点，检查暂停回放、实例、Schema 和 Viewer 批次读回。验证完成打印临时目录、大小与 SHA-256 后清除。新基线发布后才回收旧基线及过期 WAL，保留日志。未发布的基备、指针和演练副本留在 .pending。下一次执行在持锁时清理已停止的尝试，发现 PID 文件、挂载、链接、归属异常或意外目录仍会停止。Viewer 扩展表按原始导入列校验。

以下命令在主机由 root 发起，复核用已安装的管理环境。默认命令只读。主动复验在私有网络将 --dry-run 改为 --apply。复验会创建恢复点、切换 WAL 和使用临时目录，不切换主库。强制轮换用 --rotate 替换 --verify。

```sh
. /etc/taiko-da2/instance.env
package=$(systemctl show taiko-da2-backup.service -p BindReadOnlyPaths --value | cut -d: -f1)
test -d "$package/ops" || exit 1
systemd-run --pipe --wait --collect -p User=taiko-pg -p SupplementaryGroups=taiko-db \
  -p PrivateNetwork=yes -p PrivateTmp=yes -p ProtectHome=yes -p ProtectSystem=strict \
  -p WorkingDirectory=/tmp -p NoNewPrivileges=yes -p UMask=0077 \
  -p "ReadWritePaths=/var/lib/taiko-da2-backup /var/lib/taiko-da2-wal" \
  -p "BindReadOnlyPaths=$package:/opt/taiko-da2/current/lib/python3.11/site-packages/da2" \
  --setenv=PATH=/opt/taiko-pg/16.16/bin:/usr/bin:/bin \
  /opt/taiko-da2/current/bin/python -IB -m da2.ops.local_backup --scope taiko-full \
  --system-id "$TAIKO_DA2_SYSTEM_ID" --verify --dry-run
systemctl list-timers taiko-da2-backup.timer taiko-da2-watch.timer
journalctl -u taiko-da2-backup.service -u taiko-da2-watch.service -n 30
```

故障恢复先冻结入口并隔离原主库。主库不可连接时离线核 current.json、基线三个文件摘要和 WAL 连续性，归档通过 `gzip -dc -- "/var/lib/taiko-da2-wal/%f.gz" > "%p"` 恢复，使用独立空目标解开 base.tar.gz 和 pg_wal.tar.gz，后者放 pg_wal 子目录，复制 backup_manifest，执行 pg_verifybackup。沿用 restore_probe 的独立配置，指定已归档目标点，设置 recovery.signal、archive_mode=off 和 recovery_target_action=pause。严禁覆盖原 PGDATA。核对回放位置与缺失区间、权限、关系、账本和未决事件后才能另行批准提升。在线复验脚本不能替代故障时的人工选点与主库切换。
