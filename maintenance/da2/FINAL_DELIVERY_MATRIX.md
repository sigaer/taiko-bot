# DA2 最终验收矩阵

上海时间 2026-12-15。唯一验收表。每行按实际功能锁定，只有该行发现新缺陷才重开。历史报告仅作证据，优先采用最近一次覆盖同一行为的实测。生产批次为 `f7871147-2b02-4316-a7df-3dd104669a0f`。

W1 指 /mnt/data/DA2-Wave1/status.md，W2 指 [导入与回放](../../docs/da2-status.md)，W3 指 [生产投影](WAVE3_RUNTIME.md)，W4 指 [隔离写入](WAVE4_WRITES.md)，W5 指 [站点](WAVE5_VIEWER.md)、[调度](WAVE5_WRITERS.md) 和 [恢复](WAVE5_RECOVERY.md)。B、V 分别指 taiko-bot 和 taiko-forum/taiko_viewer 的迁移分支。B 的 final_ 与 production/ 相对 maintenance/da2。PG 表均取固定运行批次。各行的 PASS 只覆盖列明的功能和环境。下表 Bot、Viewer、Worker、Timer、Sync 对应 taiko-da2@ 实例，完整名称见运行手册。日志在随附证据包中。

|业务域|实际功能|代码入口|生产服务|数据来源|当前实现|缺失工作|测试证据|最终状态|
|---|---|---|---|---|---|---|---|---|
|基础|并发、角色和批次限制|B da2/ops/access.py|taiko-da2-pg|PG da2_endpoint|五身份 Unix socket、SCRAM、RLS|无|W1 故障演练、W2 72 连接、W3 160 条策略|PASS|
|灾备|同机恢复|B da2/ops/restore_probe.py|taiko-da2-backup.timer|PG 基备、WAL|封存点恢复到独立目录|无|W5 19:19 的 236 表摘要相同，2298 分区|PASS|
|灾备|整机损坏|B da2/ops/local_backup.py|taiko-da2-backup.timer|本机盘|单机风险已接受|无异机副本|W5 恢复记录|EXCEPTION ACCEPTED|
|成绩|当前成绩与历史回放|B production/recover_history.py、da2/score_history.py、taiko_store/reader.py|Bot、Viewer 读服务|PG score.history_snapshot、history_recovery、当前成绩|固定 1499 个来源，1283 个标记全量、208 个旧式全量。1491 个重放与原当前逐谱面相等，含 577 个旧链异常|无，原件与可展示数量分列|DA2-HISTORY-EVIDENCE.zip 中 per-source.csv、final.log、batch.log|PASS|
|成绩|历史缺口隔离|B production/history.sql|Bot、Viewer 读服务|PG score.history_recovery|8 个仅当前，1 份未来增量单列。2 个标识不可寻址且无绑定，未并入账号|缺少原始基线或确认身份，维持隔离|state.log、per-source.csv|EXCEPTION ACCEPTED|
|成绩|历史页面数据、变化与趋势|B taiko_store/bridge.py、V growth-history/service.ts、B center/b30_history.py|Viewer 1.28.4、Bot 0.47.1|PG score、catalog、product|1489 个有历史的来源完成应用读回。5 个绑定样本读取正式 Viewer 服务，含新旧混合与 1307 份快照。隔离 OneBot 返回走势和成绩图片|无，Viewer 测试到历史服务层|viewer.log、history-commands.log、dedup.log、ratings.log|PASS|
|成绩|Viewer 个人趋势、最佳成绩、推荐和词云出图|V services/account/charts.ts、B da2/ops/viewer_charts.py|Viewer、compute.socket|PG score、catalog|现行绑定前后核验，只读计算。V1 Top20 90 日趋势与 Bot 解码后逐像素一致|无，限正式制品计算和浏览器隔离回放|DA2-DISPLAY-1215.log，4 项出图，趋势和 B20 浏览器回放|PASS|
|成绩|本人登录后在公网生成趋势图并查看|V pages/tools/trend.vue|Viewer|PG identity、score|未登录 API 返回 401，未使用本人凭据|真实用户会话生成及收图待验证|DA2-DISPLAY-1215.log|NOT STARTED|
|展示|小咚曲目成就、评级与总游玩数|B center/display_support/draw_dress.py、metric.py|Bot 0.47.1|PG score、catalog|五个难度的成就和当前面板评级按在架谱面计算，总游玩数保留原口径|无，限九个来源与隔离双端回复|DA2-MYDON-1215.log，216 项数值一致，另有两项回归测试|PASS|
|运行|正式 Bot 的系统账号和数据库角色|B production/bot-business.conf、launch.py、da2/ops/resident.py|taiko-da2@bot|systemd、PG|UID 0，数据库登录 taiko_bot，各业务域独立角色|无|DA2-MYDON-1215.log，实际进程与 PG 会话|PASS|
|展示|小咚称号和个人布局|B center/display_settings.py、display_host_support|Bot|PG catalog.mydon_showcase、taiko_custom_titles|读取正式称号与展示设置|无，限已测样本|DA2-DISPLAY-1215.log，143 条与 5 个槽位，隔离命令出图|PASS|
|展示|个人页我的小咚图片与候选|V server/utils/account/my-don.ts、B da2/ops/viewer_charts.py|Viewer 1.28.7、compute|PG identity、score、catalog|四账号三布局并发读取，两个账号核对 48 项绘制值、85 项自定义称号|未核对浏览器登录态|[生产核对](VIEWER_MYDON_1215.md)|服务通过|
|展示|个人页称号保存|V server/infrastructure/da2/my-don.ts|Viewer 1.28.7|PG identity|同一事务更新布局与有序称号|只做事务回滚测试|[生产核对](VIEWER_MYDON_1215.md)|事务内通过|
|查询|歌曲排行真实上游结果|B center/query_cluster.py|Bot|PG catalog、score，Wahlap|地区、曲目读取及隔离期间提示已验证|待验证真实上游榜单及发送|DA2-DISPLAY-1215.log，仅内部|NOT STARTED|
|成绩|真实更新后继续保存和去重|B da2/runtime_score.py、production/history_cursor.sql|Bot、Worker|PG score.business_revision、score.observation|原进度继续递增，既有 3 份同源备份只计一次，首次续写 44 变 45|无|after-update.log、rollback.log、state.log|PASS|
|练习|历史目标、余额和推荐候选|B makina/continuous_settlement.py、portfolio/service.py、production/practice.py|Bot、Worker、practice.timer|PG growth、portfolio、score|179 条区间或游玩证据、6 条仅确认达标。8 个有奖励的来源余额相符。实算 1194 个候选|2 个多绑定游标按原规则隔离|practice.log、standing.log、business.log、sync.log|PASS|
|同步|保存、去重、回执|B da2/events.py、V server/infrastructure/da2/sync.ts|Sync、Viewer|PG score、product|独立库提交与生产回滚|无|W3 历史 403 条及冲突，W4 重启单回执|PASS|
|推荐|计算和本地确认|B taiko_bot/portfolio、da2/growth_receipts.py|Bot、Worker|PG portfolio|115 分片，204 份投递关联|无|W3 真实 24 候选、W4 重试仅一回执|PASS|
|练习|观察及检查点|B da2/shards.py|Sync、Worker|PG score|111 分片，隔离一份缺来源分片|无|W3 4888 张谱面、W4 12 检查点|PASS|
|Makina|跨周奖励、购买及幂等|B da2/growth_ledger.py|Bot、Timer|PG growth|32 表 18755 行|无|W4 首结 4、重试 0、购买仅扣一次|PASS|
|消息|内部中断恢复|B da2/ops/publication_pump.py|Worker、Timer|PG outbox、inbox|按操作号和摘要交接|无|W4 exit 75、W5 两项自动消费|PASS|
|身份|会话、撤销、重启|V server/infrastructure/da2/identity.ts|Viewer|PG identity|导入 861 账户与 790 绑定。新增 3 个无绑定测试账号均已禁用|无|W4 绑定证明、session-final.log、pg.log 撤销 3 有效 0|PASS|
|身份|跨端身份归属|V scripts/da2_identity|Viewer、Bot|隔离记录|587 个未确认身份不合并，不据此授权|继续隔离|W1、W2 身份差异|EXCEPTION ACCEPTED|
|社区|发帖、反馈、UGC 和审核仓储|V server/infrastructure/da2/community-write.ts|Viewer|PG community、ugc|按请求号去重、审核校验|无|W3 343 主题、W4 权限拒绝及隐藏重放|PASS|
|统计|Rating、曲库计算|B da2/compute.py、V server/infrastructure/da2/rating.ts|Worker、Viewer|PG compute、catalog|4 份输入及 13 参数|无|W2 6164 项复算、W3 4784 索引|PASS|
|曲库|生产目录与工单最小读权限|B maintenance/da2/final_catalog.py|Viewer、PG|冻结公开输入投影到 PG|原 8 项补齐至 19 项，另补 2026 段位，核验摘要及三处权限|无|catalog.log、dani-import.log 20/20|PASS|
|Miku|/uploadTaikoLogin 续期|Sakura_bot miku_bot/sekai/upload/taiko_login.py、B production/login.py|sekai-upload、taiko-da2-login.socket|PG score.wahlap_credential|只处理原有登录凭据。验证账号和有效期，密文按版本追加，旧 JSON 写入器已移除|未主动替换有效生产凭据|8580d221，10 项测试，原凭据本机幂等 200，无效公网 400，其他游戏 OPTIONS 200|PASS|
|年度|虹2025 下线|V server/middleware、server/plugins/annual-summary.ts|Viewer|关闭|不启动生成器|无|W5 五个路径 410|PASS|
|同步|当前本人国服成绩拉取与提交|B update_user.py、native_wahlap_update.py、da2/wahlap.py|Bot|PG principal、score 与 Wahlap|上游四请求、身份复核、历史基线及新成绩原子写入|无|recovery.log，201、201、200、200，重试后独立读回，两个事件均已交接|PASS|
|绑定|当前国服绑定对应当前成绩|B da2/runtime_score_binding.py|Bot|PG principal.bind、score.source|2409 条中 2395 条匹配，涉及 1718 个不同鼓众 ID|14 个 ID 各缺 1 条当前成绩，13 个未见旧清单，1 个仍保留隔离|23:44 正式批次绑定复查，recommendation.log|FAIL|
|消息|正式 QQ 接收、匹配、回复|B taiko_bot/bootstrap.py、runtime/message_channels.py、center/update_cluster.py|Bot|官方 WebSocket、PG control|正式凭据由 systemd 装载，按原规则回复|无|production.log，22:43:37 实收更新指令，22:43:38 返回发送成功，另有推荐、Makina 响应|PASS|
|消息|OneBot 反向连接及路由|B onebot_runtime/adapter.py、da2/control_routing.py、production/taiko-onebot.conf|Nginx、Bot|原有客户端、PG control|37564 反向 WS，仅原连接来源与账号组合，PG 路由共用会话|本次启动记录 16 次连接，未据此认定所有客户端均在线|production.log 真实接入和来信，isolated.log 21 个连接、匹配、发送及应答|PASS|
|消息|OneBot 正式会话 taikoupdate 的回复回执|B center/update_cluster.py|Bot|正式 OneBot|正式来信命中 update_cluster 并返回发送回执|无，限发送回执|23:42:14 至 23:42:48，recommendation.log|PASS|
|消息|正式 QQ 完整更新后自动回复|B center/update_cluster.py、native_wahlap_update.py|Bot|PG score、Wahlap|23:33:13 实收并匹配，四次上游请求成功，23:33:50 发送成功。PG 独立读回 1269 条当前成绩、45 份历史|无，发送回执不代表用户已读|messages.log、after-update.log、state.log|PASS|
|消息|查分、Rating、推荐和图片|B player/entry.py、b30.py、recommendation.py、public/catalog_provider.py|Bot|PG score、catalog、portfolio|已验证未绑定提示、公开可见账号查分和 Rating 图片、QQ 图片链接|无，限所列用例|isolated.log，正式 QQ 推荐回执见 production.log，修正字体读取后双端隔离收图见 recommendation.log|PASS|
|开放|正式流量切换|B production/publish.py、taiko-da2-www.socket|Nginx、Viewer|正式 PG 制品|公网 HTTPS、旧论坛有效证书及 301，独立 Unix socket|无|21:21:30 https.log、修复后 verify.log、cn.log、formal.log|PASS|
|保留|清理历史|B maintenance/da2/production/freeze.py|taiko-da2-freeze|旧库与文件|维持封存|迁移确认及独立授权|fence.log 七处只读|NOT AUTHORIZED|
|客户端|公开目录、资源清单和下载|V server/infrastructure/da2/publication-catalog.ts|Viewer|PG catalog、已发布 ZIP|沿用原协议，仅挂载只读资源|无，未做整包带宽测试|W5 16 份下载摘要全匹配、probe.log 200|PASS|
|页面|登录、会话、公开页及论坛|V server/infrastructure/da2/identity.ts、community.ts|Viewer|PG identity、community|HTTPS 实际登录、个人页和工单列表、重启保持、退出后重放拒绝|无|W5 浏览器、session-final.log、verify.log|PASS|
|客服|工单创建、详情、回复、关闭|V server/infrastructure/da2/tickets.ts|Viewer|PG community、identity|隔离库验证跨用户拒绝、去重和客服权限|无|social.log|PASS|
|社区|关注、拉黑、解除|V server/infrastructure/da2/relationships.ts|Viewer|PG community|双向事务互斥，拉黑清理关注|无|social.log|PASS|
|开发者|注册、授权、证明和撤销|V server/infrastructure/da2/grants.ts|Viewer|PG product、identity|已批准应用和已验证绑定，隔离库验证|无|grants.log|PASS|
|开发者|授权管理页面|V pages/account/developer、server/services/developer-api-v1|Viewer|功能开关|开关关闭时页面按约定返回 404|未验证开关开启下的浏览器流程|W5 grants 404、grants.vue 第 8 行、common.ts enabled|NOT STARTED|
|身份|OIDC 单次同意、授权与会话撤销|V server/infrastructure/da2/oidc.ts|Viewer|PG identity|错码拒绝、消费一次、会话撤销后授权失效|无|auth.log 隔离库|PASS|
|后台|审核与管理员操作记录|V server/infrastructure/da2/admin.ts、community-write.ts|Viewer|PG admin、community、ugc|审核仓储和管理审计记录分开验证|无|W4、auth.log 隔离库|PASS|
|后台|管理登录后的整页操作|V server/utils/admin、server/infrastructure/da2|Viewer|管理认证 API、正式 PG 和原资源|登录、工作台、活跃、UGC、题库、封面、称号及别名读取已核对|全部写入及管理员浏览器逐页复核未完成|[生产验收](VIEWER_ADMIN_1215.md)|PARTIAL|
|成绩|当前绑定歌曲列表与单曲|V server/infrastructure/catalog-identity.ts、server/utils/account/songs.ts|Viewer、read.socket|PG catalog、score、identity|统一 16 MiB 读取限制，修复旧池调用|无|compiled-final.log song|PASS|
|成绩|锁定和解锁谱面|V server/infrastructure/da2/song-locks.ts、B production/song_locks.sql|Viewer|PG score、identity|校验当前绑定、撤销、原生排他锁|无|lock.log 合成身份并发及越权测试|PASS|
|成绩|人工创建、修改、历史回滚与生命周期|V server/services/account/manual-creation.ts、B production/publish.py|Viewer、read.socket|PG 既有记录|关闭编辑和人工账号管理，保留查询、锁定|写入及历史回滚未迁完|原 queues.log、verify.log 五个 POST 403|FAIL|
|曲库|定数表首页、难度筛选和搜索|V server/infrastructure/da2/constants.ts、Table.vue|Viewer 1.28.6|PG catalog.v2_chart、item、dataset|同一正式批次关联歌曲，缺行或无在架谱面报错。完整发布不再显示家用机回退提示|无|12 月 15 日公网 62 页与库内原始 CSV 逐字段一致，6164 张谱面含在架 2510 张。1440 和 390 像素下筛选松 2914、表 2854、里 396，搜索 NAKED GLOW 表谱 823 音符、主定数 7.26。清除 8 份旧接口缓存后复测通过|PASS|
|进度|星级、段位、命名列表、定数图|B da2/ops/compute_worker.py、V server/services/account/progress.ts|Viewer、compute.socket|PG score、catalog，图片素材只读|2026 先核实段位存在再渲染，编号也从 PG 取|无|compiled.log progress、progress-more.log named/constant、dani.log 初段|PASS|
|个性化|普通推荐、成长和数值 Rating|V server/services/account/python-compute.ts、B da2/ops/compute_worker.py|Viewer、compute.socket|PG score、catalog|已绑定身份，Viewer 和计算进程分离|无|computation.log growth/ordinary、compiled.log rating|PASS|
|个性化|推荐组合和可见卡片详情|V server/services/recommendation-portfolio/provider.ts、B taiko_bot/portfolio/viewer_read.py|Viewer、compute.socket|PG portfolio、score|本地套接字校验对端，核对发布序号和指纹|无|portfolio2.log、compiled.log portfolio|PASS|
|随机 Rating|个人计算和分布读取|V server/infrastructure/da2/random-v2.ts、v2RandomRating.ts|Viewer|PG catalog.random_v2、score|按歌曲 ID 与难度匹配，模型和汇总文件仍做完整性校验|无|compiled.log、mapping.log|PASS|
|随机 Rating|旧结果复用及新增补算|V server/services/content/randomV2Catalog.ts、B production/random_increment.py|Viewer、catalog.service|PG v2_chart、random_v2_increment|复用 6156，补算 4，合格 6115，质量排除 45，另 4 跳过|无|increment.log、increment-skip.log、public.log|PASS|
|练习包|可确认的谱面和音频发布|B final_assets.py、final_media.py|Viewer|PG 曲目路径，ESE、OurTaiko 媒体|2990 条引用有配对，5918 个去重文件，所有音频文件头已查|无|assets-final.log、probe.log、media.log 五份 ZIP 解包|PASS|
|练习包|其余 6 条曲目引用|B final_assets.py、V songTjaBundle.ts|Viewer|PG catalog|1397、1543、1544、101622 无路径，101620、101621 缺可确认原件，分别隐藏下载|仍缺六份可靠资源|原 media-gaps.log、public.log 逐首 404|FAIL|
|OurTaiko|官方全量及分页接口、快照入库|B taiko_bot/offline/ourtaiko_catalog.py、da2/ourtaiko.py|Worker|正式 API 格式、PG catalog.ourtaiko_input|校验覆盖和唯一 ID，冻结快照 2993 条，禁旧缓存刷新|无，限离线契约和导入|ourtaiko.log、api-input.log、api-catalog.log|PASS|
|曲库作业|09:42 正式 API 更新与新增曲目发布|B production/catalog_refresh.py、catalog_refresh.sql|catalog.timer、Worker|PG catalog|单独抓取、校验、新 ID 追加、保留原版，失败回滚|本次无真实新增，发布分支用事务回滚验证|ourtaiko.log、rollback.log、status.log|PASS|
|群聊插件|群开关和分日计数|B da2/groupmate.py、production/build-groupmate.py|Bot|PG control.groupmate_state|固定依赖摘要，按上海日期读取，保留原记录|无|group-import.log 4/12/18、group-state.log、startup.log|PASS|
|调度|内部消息轮询与进程驻留|B da2/ops/resident.py、publication_pump.py|Worker、Timer|PG control、score、portfolio|Worker 每秒观察，Timer 当前每 30 秒交接|无|W5 两条自动交接、residents.log、health.log|PASS|
|同步|查未决采集、拒绝未授权新请求|B da2/ops/resident.py、V server/infrastructure/da2/sync.ts|Sync、Viewer|PG score、product|只核查，不自动重发|无|residents.log、queues.log 均 0|PASS|
|后台|Viewer 流量采集|V server/plugins/viewer-traffic.ts、server/infrastructure/da2/traffic.ts|Viewer|本站日志输入、PG admin|从原游标续读，分钟桶和游标原子提交，保留历史|无|traffic.log 回滚及去重、traffic-before.log 和 traffic-after.log 积压归零|PASS|
|隔离|运行进程禁旧文件、SQLite、MySQL|B production/guard.mjs、legacy_guard.py、install-fence.py|五实例、两 socket、旧服务|PG、只读媒体|15 个旧入口按已接收批次禁启，七处旧数据只读，共享 MySQL 保留|无，限已启动进程|health.log、fence.log、probe.log|PASS|
|隔离|线上业务禁用旧存储|B production/guard.mjs、legacy_guard.py、publish.py|五实例、Miku|PG、只读媒体|旧路径隔离，旧写入入口拒绝，人工操作关闭|人工写入和资源缺口按各自行处理|denied.log、frozen.log、verify.log、pg.log|PASS|
|构建|生产 wheel 与 Nuxt SSR|B pyproject.toml、V nuxt.config.ts|Bot、Viewer|固定依赖和生产配置|0.47.1、1.28.4，段位页按请求读取|无|build.log、wheel.sha256、view-final.sha256|PASS|
|冷启动|私网进程、套接字、停止和恢复|B final_runtime.py、production/taiko-da2-internal.target|五实例和两个 socket|PG、systemd 加密凭据|已启用私网目标，停止时回收登录权|无，未重启整机|stop5.log、runtime.log、enable.log、health.log|PASS|
|技术债|历史类型诊断|V tsconfig.json|Viewer|构建输出|293 降至 292，新增 0|余项单列，不阻断内部运行|type-final.log|EXCEPTION ACCEPTED|
|外部|邮件、实际 OIDC 回调和对外通知|V server/utils/support.ts、reverse-oidc|Viewer|PG 待发送、未对外连接|不宣称送达|真实发送与回调授权|tickets.ts 保留 pending，未启动对外适配器|NOT AUTHORIZED|
|公网|重启转发和连续监控|B production/taiko-da2-www.service、taiko-da2-https.timer|Nginx、systemd|公开域名 TLS|热修切换曾有一次 502，增加就绪等待|无|restart.log 修复后跨重启 16/16 为 200，status.log|PASS|
|社区|补登记已发布谱面和 UGC 查询|B production/ugc_registry.sql、V server/services/ugc/chart.ts|Worker、Viewer|PG catalog、ugc|保留旧 ID 和审核状态，新增 6461，重复写入 0|无|registry.log、verify.log，已下架谱面 410|PASS|
|推荐|常驻推荐预计算及个人组合|B taiko_bot/portfolio/monitor.py、production/bot-business.conf|Bot、compute.socket|PG portfolio、score|PG 通知与定时追赶，24 份池中上线后新增 1 份|无|pg.log、compute.log、compiled.log|PASS|
|练习|Practice 和 Makina 发布后核对|B production/practice.py|practice.timer|PG growth、principal、score|确认一个游标从 16 到 19，两个多绑定游标未自动处理|不推断身份或补发奖励|sync.log、W4 结算回放|PASS|
|曲库|已有维护字段替换和新媒体自动生成|B production/catalog_refresh.py|catalog.timer|PG catalog|只追加可确认曲目，保留原字段与资源|原始层 13 项差异未覆盖，新音频和谱面不自动发布|ourtaiko.log|NOT STARTED|
