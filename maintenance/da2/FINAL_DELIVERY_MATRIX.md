# DA2 最终验收矩阵

上海时间 2026-12-14。唯一验收表。每行按实际功能锁定，只有该行发现新缺陷才重开。历史报告仅作证据，优先采用最近一次覆盖同一行为的实测。生产批次为 `f7871147-2b02-4316-a7df-3dd104669a0f`。

W1 指 /mnt/data/DA2-Wave1/status.md，W2 指 [导入与回放](../../docs/da2-status.md)，W3 指 [生产投影](WAVE3_RUNTIME.md)，W4 指 [隔离写入](WAVE4_WRITES.md)，W5 指 [站点](WAVE5_VIEWER.md)、[调度](WAVE5_WRITERS.md) 和 [恢复](WAVE5_RECOVERY.md)。B、V 分别指 taiko-bot 和 taiko-forum/taiko_viewer 的迁移分支。B 的 final_ 与 production/ 相对 maintenance/da2。PG 表均取固定运行批次。各行的 PASS 只覆盖列明的功能和环境。下表 Bot、Viewer、Worker、Timer、Sync 对应 taiko-da2@ 实例，完整名称见运行手册。日志在随附证据包中。

|业务域|实际功能|代码入口|生产服务|数据来源|当前实现|缺失工作|测试证据|最终状态|
|---|---|---|---|---|---|---|---|---|
|基础|并发、角色和批次限制|B da2/ops/access.py|taiko-da2-pg|PG da2_endpoint|五身份 Unix socket、SCRAM、RLS|无|W1 故障演练、W2 72 连接、W3 160 条策略|PASS|
|灾备|同机恢复|B da2/ops/restore_probe.py|taiko-da2-backup.timer|PG 基备、WAL|封存点恢复到独立目录|无|W5 19:19 的 236 表摘要相同，2298 分区|PASS|
|灾备|整机损坏|B da2/ops/local_backup.py|taiko-da2-backup.timer|本机盘|单机风险已接受|无异机副本|W5 恢复记录|EXCEPTION ACCEPTED|
|成绩|当前与历史读取|B da2/runtime_score.py|Bot|PG score|535 完整、1500 仅当前，其中 2 个键不可寻址，未投影 33|无|W1 241789 步，W3 2033 个可寻址及两类 Rating|PASS|
|同步|保存、去重、回执|B da2/events.py、V server/infrastructure/da2/sync.ts|Sync、Viewer|PG score、product|独立库提交与生产回滚|无|W3 历史 403 条及冲突，W4 重启单回执|PASS|
|推荐|计算和本地确认|B taiko_bot/portfolio、da2/growth_receipts.py|Bot、Worker|PG portfolio|115 分片，204 份投递关联|无|W3 真实 24 候选、W4 重试仅一回执|PASS|
|练习|观察及检查点|B da2/shards.py|Sync、Worker|PG score|111 分片，隔离一份缺来源分片|无|W3 4888 张谱面、W4 12 检查点|PASS|
|Makina|跨周奖励、购买及幂等|B da2/growth_ledger.py|Bot、Timer|PG growth|32 表 18755 行|无|W4 首结 4、重试 0、购买仅扣一次|PASS|
|消息|内部中断恢复|B da2/ops/publication_pump.py|Worker、Timer|PG outbox、inbox|按操作号和摘要交接|无|W4 exit 75、W5 两项自动消费|PASS|
|身份|会话、撤销、重启|V server/infrastructure/da2/identity.ts|Viewer|PG identity|861 账户、790 绑定，未提升隔离记录|无|W3 导入、W4 绑定证明、W5 浏览器退出 401|PASS|
|身份|跨端身份归属|V scripts/da2_identity|Viewer、Bot|隔离记录|587 个未确认身份不合并，不据此授权|继续隔离|W1、W2 身份差异|EXCEPTION ACCEPTED|
|社区|发帖、反馈、UGC 和审核仓储|V server/infrastructure/da2/community-write.ts|Viewer|PG community、ugc|按请求号去重、审核校验|无|W3 343 主题、W4 权限拒绝及隐藏重放|PASS|
|统计|Rating、曲库计算|B da2/compute.py、V server/infrastructure/da2/rating.ts|Worker、Viewer|PG compute、catalog|4 份输入及 13 参数|无|W2 6164 项复算、W3 4784 索引|PASS|
|曲库|生产目录与工单最小读权限|B maintenance/da2/final_catalog.py|Viewer、PG|冻结公开输入投影到 PG|原 8 项补齐至 19 项，另补 2026 段位，核验摘要及三处权限|无|catalog.log、dani-import.log 20/20|PASS|
|Miku|阻断旧登录写入|Sakura_bot miku_bot/sekai/upload/taiko_login.py|sekai-upload、sekai-haruki|维护及批次标志|处理请求体前拒绝|无|0f109591、miku.log 503/404、普通 OPTIONS 200|PASS|
|年度|虹2025 下线|V server/middleware、server/plugins/annual-summary.ts|Viewer|关闭|不启动生成器|无|W5 五个路径 410|PASS|
|外部|真实成绩拉取|B taiko_bot/runtime/player/center/update_user.py|Sync|Wahlap|未调用|专用身份授权|W4 仅替代上游|NOT AUTHORIZED|
|外部|实际消息收发|B taiko_bot/bootstrap.py|Bot|QQ|未注册适配器|外测授权|W5 无外发|NOT AUTHORIZED|
|开放|正式流量切换|B maintenance/da2/live_edge.py|Nginx|维护配置|维持 503|Owner 明确开放|health.log 六个本机路径|NOT AUTHORIZED|
|保留|清理历史|B maintenance/da2/production/freeze.py|taiko-da2-freeze|旧库与文件|维持封存|迁移确认及独立授权|fence.log 七处只读|NOT AUTHORIZED|
|客户端|公开目录、资源清单和下载|V server/infrastructure/da2/publication-catalog.ts|Viewer|PG catalog、已发布 ZIP|沿用原协议，仅挂载只读资源|无，未做整包带宽测试|W5 16 份下载摘要全匹配、probe.log 200|PASS|
|页面|登录、会话、公开页及论坛|V server/infrastructure/da2/identity.ts、community.ts|Viewer|PG identity、community|W5 浏览器与本次生产私网分别验证|无|W5 77 次访问、probe.log 论坛 200、匿名账户 401|PASS|
|客服|工单创建、详情、回复、关闭|V server/infrastructure/da2/tickets.ts|Viewer|PG community、identity|隔离库验证跨用户拒绝、去重和客服权限|无|social.log|PASS|
|社区|关注、拉黑、解除|V server/infrastructure/da2/relationships.ts|Viewer|PG community|双向事务互斥，拉黑清理关注|无|social.log|PASS|
|开发者|注册、授权、证明和撤销|V server/infrastructure/da2/grants.ts|Viewer|PG product、identity|已批准应用和已验证绑定，隔离库验证|无|grants.log|PASS|
|开发者|授权管理页面|V pages/account/developer、server/services/developer-api-v1|Viewer|功能开关|开关关闭时页面按约定返回 404|未验证开关开启下的浏览器流程|W5 grants 404、grants.vue 第 8 行、common.ts enabled|NOT STARTED|
|身份|OIDC 单次同意、授权与会话撤销|V server/infrastructure/da2/oidc.ts|Viewer|PG identity|错码拒绝、消费一次、会话撤销后授权失效|无|auth.log 隔离库|PASS|
|后台|审核与管理员操作记录|V server/infrastructure/da2/admin.ts、community-write.ts|Viewer|PG admin、community、ugc|审核仓储和管理审计记录分开验证|无|W4、auth.log 隔离库|PASS|
|后台|管理登录后的整页操作|V server/utils/admin/auth.ts|Viewer|管理认证 API、PG admin|管理页仅观察到登录跳转|外部管理认证实测未授权|W5 15 次跳转、auth.ts 远程认证|NOT AUTHORIZED|
|成绩|当前绑定歌曲列表与单曲|V server/infrastructure/catalog-identity.ts、server/utils/account/songs.ts|Viewer、read.socket|PG catalog、score、identity|统一 16 MiB 读取限制，修复旧池调用|无|compiled-final.log song|PASS|
|成绩|锁定和解锁谱面|V server/infrastructure/da2/song-locks.ts、B production/song_locks.sql|Viewer|PG score、identity|校验当前绑定、撤销、原生排他锁|无|lock.log 合成身份并发及越权测试|PASS|
|成绩|人工创建、修改、历史回滚与生命周期|V server/services/account/manual-creation.ts、source-lifecycle-recovery.ts、taiko-publication/client.ts|Viewer、read.socket|PG 有历史记录|生产仅接受读租约，旧恢复器仍需旧池，已禁用|手工写入、备份恢复和后台重试尚未接通|queues.log 创建 ready 18、生命周期 published 14，未决 0，代码拒绝 write|FAIL|
|进度|星级、段位、命名列表、定数图|B da2/ops/compute_worker.py、V server/services/account/progress.ts|Viewer、compute.socket|PG score、catalog，图片素材只读|2026 先核实段位存在再渲染，编号也从 PG 取|无|compiled.log progress、progress-more.log named/constant、dani.log 初段|PASS|
|个性化|普通推荐、成长和数值 Rating|V server/services/account/python-compute.ts、B da2/ops/compute_worker.py|Viewer、compute.socket|PG score、catalog|已绑定身份，Viewer 和计算进程分离|无|computation.log growth/ordinary、compiled.log rating|PASS|
|个性化|推荐组合和可见卡片详情|V server/services/recommendation-portfolio/provider.ts、B taiko_bot/portfolio/viewer_read.py|Viewer、compute.socket|PG portfolio、score|本地套接字校验对端，核对发布序号和指纹|无|portfolio2.log、compiled.log portfolio|PASS|
|随机 Rating|实验读取、个人计算与版本保护|V server/infrastructure/da2/random-v2.ts、v2RandomRating.ts|Viewer|PG catalog.random_v2、score|保留错版标识和原过滤规则|无|experiment.log 200、compiled-final.log random|PASS|
|随机 Rating|符合当前曲库的随机估算|V server/services/content/randomV2Catalog.ts|Viewer|12 月 2 日实验|6156 条版本不匹配，4 张原规则跳过，符合条件 0|缺当前曲库同版本实验，禁止放宽质量规则|simulation-quality.log|FAIL|
|练习包|可确认的谱面和音频发布|B final_assets.py、final_media.py|Viewer|PG 曲目路径，ESE、OurTaiko 媒体|2990 条引用有配对，5918 个去重文件，所有音频文件头已查|无|assets-final.log、probe.log、media.log 五份 ZIP 解包|PASS|
|练习包|其余 6 条曲目引用|B final_assets.py|Viewer|PG catalog|4 条无路径，2 条同名谱面摘要不符，未替换|缺可核实的原版资源|media-gaps.log|FAIL|
|OurTaiko|官方全量及分页接口、快照入库|B taiko_bot/offline/ourtaiko_catalog.py、da2/ourtaiko.py|Worker|正式 API 格式、PG catalog.ourtaiko_input|校验覆盖和唯一 ID，冻结快照 2993 条，禁旧缓存刷新|无，限离线契约和导入|ourtaiko.log、api-input.log、api-catalog.log|PASS|
|曲库作业|09:42 更新与新版本发布|B da2/ourtaiko.py、taiko_bot/offline/song_update_task.py|Timer、Worker|PG 版本化输入|旧定时任务禁用，入库与正式发布分离|未将完整曲库、关联资源及回退接到自动发布|fence.log、resident.py 只调度内部发布|FAIL|
|群聊插件|群开关和分日计数|B da2/groupmate.py、production/build-groupmate.py|Bot|PG control.groupmate_state|固定依赖摘要，按上海日期读取，保留原记录|无|group-import.log 4/12/18、group-state.log、startup.log|PASS|
|调度|内部消息轮询与进程驻留|B da2/ops/resident.py、publication_pump.py|Worker、Timer|PG control、score、portfolio|Worker 每秒观察，Timer 当前每 30 秒交接|无|W5 两条自动交接、residents.log、health.log|PASS|
|同步|查未决采集、拒绝未授权新请求|B da2/ops/resident.py、V server/infrastructure/da2/sync.ts|Sync、Viewer|PG score、product|只核查，不自动重发|无|residents.log、queues.log 均 0|PASS|
|后台|Viewer 流量采集|V server/plugins/viewer-traffic.ts、server/infrastructure/da2/traffic.ts|Viewer|本站日志输入、PG admin|从原游标续读，分钟桶和游标原子提交，保留历史|无|traffic.log 回滚及去重、traffic-before.log 和 traffic-after.log 积压归零|PASS|
|隔离|运行进程禁旧文件、SQLite、MySQL|B production/guard.mjs、legacy_guard.py、install-fence.py|五实例、两 socket、旧服务|PG、只读媒体|15 个旧入口按已接收批次禁启，七处旧数据只读，共享 MySQL 保留|无，限已启动进程|health.log、fence.log、probe.log|PASS|
|隔离|全生态业务替换|V manual-lifecycle.ts、B song_update_task.py|Viewer、Timer、Worker|旧路径保持不可用|部分业务仍需旧入口，不能直接启用|见手工成绩、曲库作业两行|上述两个入口及 queues.log|FAIL|
|构建|生产 wheel 与 Nuxt SSR|B pyproject.toml、V nuxt.config.ts|Bot、Viewer|固定依赖和生产配置|0.47.1、1.28.4，段位页按请求读取|无|build.log、wheel.sha256、view-final.sha256|PASS|
|冷启动|私网进程、套接字、停止和恢复|B final_runtime.py、production/taiko-da2-internal.target|五实例和两个 socket|PG、systemd 加密凭据|已启用私网目标，停止时回收登录权|无，未重启整机|stop5.log、runtime.log、enable.log、health.log|PASS|
|技术债|历史类型诊断|V tsconfig.json|Viewer|构建输出|293 降至 292，新增 0|余项单列，不阻断内部运行|type-final.log|EXCEPTION ACCEPTED|
|外部|邮件、实际 OIDC 回调和对外通知|V server/utils/support.ts、reverse-oidc|Viewer|PG 待发送、未对外连接|不宣称送达|真实发送与回调授权|tickets.ts 保留 pending，未启动对外适配器|NOT AUTHORIZED|
