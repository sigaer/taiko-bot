# Wave 5 生产恢复判定

**2026-12-14 上海时间，HOLD。继续 503，禁止恢复 Bot、Viewer、外部回调与生产写入。**

19:42:49 现场取样，15 项检查对象 inactive，独立 dispatch 未安装，七处旧存储只读。六个站点路径通过本机 TLS SNI 均返回 503。未验证外部 CDN。共享 Nginx、MySQL 和 cron 活跃。19:43:59 复核，生产五个应用角色 NOLOGIN，应用会话 0，测试库应用 CONNECT 0。未部署候选或清理生产数据。

## 外部授权与影响

|能力|判定|影响|
|---|---|---|
|Wahlap 真实成绩同步|NOT AUTHORIZED|没有使用外部身份或请求上游。仅使用本地数据驱动内部交接，无法确认真实认证、上游响应、拉取与回执|
|QQ 实际消息收发|NOT AUTHORIZED|未用历史账号、未对群或用户发消息。未验证真实入站、平台投递和回执。内部队列结果不能代表 QQ 回执|

以上两项不计失败，待有明确授权的专用身份与收发范围后补验。其他独立验收已继续。即使单独排除这两项，下述内部缺口仍不允许开放。

## 真实恢复与权限

- 生产运行批次 f7871147-2b02-4316-a7df-3dd104669a0f。19:19 完成单机物理备份及 WAL 恢复，独立目录和私有网络，备份校验通过。恢复 2,298 个分区，Viewer 250 个批次、113,522 行、20,949 个文档节点。236 张业务表两侧二进制摘要均为 c517e8177d65877ab139f8a9758decda7a3704c965f0670d8c933ffb3950f9e3。恢复实例已停止。只具备同机恢复能力，整机或物理盘损坏可能无法恢复，Owner 已接受该风险。
- 此次恢复使用既有验证程序。新封装核对 local_backup 和 restore_probe 源码与候选包一致并完成 dry-run。恢复时间早于后续浏览器和 Worker 试验，各证据按时间独立使用。
- 生产授权固定到上述运行批次，核对五个角色及 160 条 pinned_run、4 条 practice_source、1 条 addressable_source 策略。隔离运行批次 b19487b5-992e-466c-8851-c7fab839db21 使用专用数据库 taiko_da2_wave5。只在私有服务存活期间按需临时开放该库角色。测试结束恢复 bootstrap HBA，隔离会话全部撤销。没有把隔离运行批次转为生产。
- 生产八项原有目录记录的原始字节长度与摘要匹配。封存候选含 19 项，生产缺十份公开 JSON 对应的 PG 数据及 progress-options-v1。缺工单内容、消息元数据与公开目录原始字节读取权限。readiness 和 wave5_catalog.sha256 列明具体差异。生产应用连接仍限制写入。不得将测试库授权或带测试身份的初始化语句复制到生产。

## 执行记录和剩余条件

1. [Viewer 回归和诊断](WAVE5_VIEWER.md) 及 [旧存储和 Miku](WAVE5_STORAGE.md)。补齐冻结源的目录发布和最小读取权限，解决多曲目音频发布，回归未覆盖的授权、管理和绑定账户分支。候选读取接口通过不代表生产发布已完成。
2. [Writer 与自动任务](WAVE5_WRITERS.md)。内部两条消息自动投递和独立退出重启已验证。仍须替换旧系统服务、完成后台生命周期、业务调度和外部入口隔离。Miku 5225 仍进入旧处理逻辑。
3. Bot 离线 wheel 和 Viewer 生产构建已完成。自动投递使用首版 wheel f55866a584c82cca5af95f76a3a041e01b205b385fef8fad71e3fc8fb9965183。新增驻留退出处理后，最终 wheel 为 4bd2be2a31b081b55f056831c30f6d28a28541a743faf095168dc34028d08da2。Viewer 6,322 个文件与隔离运行目录逐项一致，清单摘要 dfee5651a8f65238c56700cd3db683074c2f481f491879518e774edee7fe8d8a。未进行生产服务启动测试。
4. [分层启动](SERVICE_STARTUP_ORDER.md) 之前核对最终差量、水位、幂等回执、旧池封锁、部署身份、恢复点和授权范围。未决操作逐个查账并隔离。失败保持封闭，按 [回滚手册](ROLLBACK_RUNBOOK.md) 处理，禁止在新旧写入不一致时回切。

## 运维入口

在对应提交的 Bot 源码根、维护主机上运行。所有命令要求明确范围。以下只读演练在本轮执行，start 和 readiness 预期返回 2，restore 返回 0。

```sh
/usr/bin/python3 -IB maintenance/da2/wave5_ops.py --scope taiko-full --dry-run start
env -i PATH=/usr/bin:/bin /usr/bin/python3 -IBu maintenance/da2/wave3.py --scope taiko-full --dry-run wave5 --step readiness
/usr/bin/python3 -IB maintenance/da2/wave5_ops.py --scope taiko-full --dry-run restore
```

start 列出 postgres、repositories、identity、scores、growth、web、workers-up、timers 八层，检查包括 timer 对应 service 在内的入口。目前九个服务不符合要求。实际动作必须指定 --apply、--window 和单一 --step，复用现有窗口顺序、证据、主机和批准记录检查。postgres 层先核对目录与权限。该入口不支持开放流量。

restore 的 --apply 仅供维护中进行独立恢复验证，会生成命名恢复点并切换 WAL，不会替换主库。必须保留原备份链和匹配的程序。当前不执行实际启动或任何回切。验收步骤受运行标识、主机、数据库、HBA 与角色约束，已封存的写入场景不可用作生产初始化程序。
