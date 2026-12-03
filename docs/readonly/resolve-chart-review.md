# Taiko AI Adapter P0.1 · Owner Review

2026-12-01（上海时间）。本地开发候选仅实现 `resolve_chart`。开发前后 Bot 主进程均为 PID 3963635，启动时间为 2026-11-30 21:14:06 CST。生产服务、OpenClaw QQ 权限与 Viewer 均未变更，Git 改动未暂存、提交或推送。

## 基线与代码

| 项目 | 核验结果 |
| --- | --- |
| 开发仓库 | `/home/sigaer/taiko-bot`，`main` 与本地 `origin/main` 均在 `997f868c0f5ee9e2c2f44a030088c840e81bf113`（0.26.6） |
| 生产 Bot | `taiko-bot.service` active。启动参数为 `/opt/taiko-bot/current/bin/python -I -m taiko_bot`，进程已映射文件来自 `/opt/taiko-bot/releases/0.26.6`，与安装包 metadata 一致 |
| 安装依赖 | Bot 0.26.6、Application 0.9.2、Core 0.1.1、Contract 0.1.0。Adapter 与真实 HTTP 抽验使用这些安装依赖 |
| 原有工作区差异 | ` M web.conf`、`?? v1_test_report.md`。本轮保留原状。未使用 0.26.5 候选工作树 |
| R0 证据 | `/home/openclaw/audit-artifacts/taiko-ai-capability-r0/audit-evidence.json`，SHA-256 `87b872fb257b57b347532ce10a8e00ef8b17b3096b38e4ffbdd98de0ca42fe33` |
| R0 契约 | 同目录 `taiko-readonly-tools-v1.schema.json`，SHA-256 `4c7685517a6bf7c835d90c9e7f78b51898368896b4b48901d557d320fe508af8` |

- HTTP 与鉴权入口在 `taiko_bot/readonly/service.py`。支持的启动方式为 `python -B -m taiko_bot.readonly.service`，通过环境注入专用 `TAIKO_READONLY_BEARER`。入口固定绑定 `127.0.0.1:18794`。本轮仅在临时回环端口执行集成测试。
- `taiko_bot/readonly/resolve.py` 负责候选、过滤和响应。`blocks.py` 识别源谱块，`files.py` 限制可读取文件，`envelope.py` 与 `provider_code.py` 负责契约及来源标识。
- 原 `runtime/public/catalog.py` 的存储实现已抽到 `taiko_bot/catalog_store.py`。原模块保留 Bot 请求级快照和导入入口。Adapter 使用独立的内存实例，直接调用 `CatalogSnapshot.query → query_music(SongQueryContext)`。精确 ID 查现有索引。匹配采用 Bot 的曲名、别名、读音、部分名称和模糊算法。最终模糊评分阶段使用相同的预处理候选、`song_similarity` 和 `fuzz.ratio`，收集达到中心端阈值 75 的歌曲，保留分数。原 Bot 查询依赖与默认结果选择方式均保持原状。
- 测试在 `tests/readonly/test_resolve_chart.py`。原快照回归的 monkeypatch 改为指向抽出的存储模块。

## 接口契约

`POST /internal/v1/taiko-readonly/tools/resolve_chart` 接受 `Content-Type: application/json`，鉴权为 `Authorization: Bearer <service-token>`。调用者发送 input 对象，收到 output 对象。附带的 JSON Schema 根节点校验捕获的完整 exchange，两个可独立引用的定义是 `#/$defs/resolve_chart_input` 和 `#/$defs/resolve_chart_output`。Schema 保留 R0 所需定义，收窄了 P0.1 的 resolution 枚举。[接口 Schema](resolve-chart.schema.json)

```json
{"query":"NAKED GLOW","region":"UNKNOWN","gameVersion":null,"course":"Oni","maxCandidates":5}
```

`query` 与正整数 `songId` 二选一。按 R0 必须提供 `region` 和 `gameVersion`。无区域筛选用 `UNKNOWN`，无版本筛选用 `null`。可选 course 为 Easy、Normal、Hard、Oni、Edit。候选数范围 1–20，默认 20。

| 返回字段 | 语义 |
| --- | --- |
| `status` | R0 外层状态 OK / PARTIAL / ERROR。输入、鉴权、数据源错误也有完整 envelope |
| `data.resolution` | 唯一且已验证为 EXACT。多个或单个待验证候选为 AMBIGUOUS。有效范围内没有候选为 UNMATCHED |
| `candidates[]` | 每项分别记录 songId、course、side、branchPath、chartId、原始 TJA SHA-256、从 1 起算的 `#START` 行和匹配依据。缺失源块的候选使用目录级标识及 null 源身份 |
| `maxCandidates` | 先做范围过滤，再展开谱块，至少多探测一项。发生截断时保留歧义并返回 `CANDIDATES_TRUNCATED` |
| `parsing` | null。本轮只核对谱块边界，不提供完整解析产物 |
| `freshness` | CURRENT 表示此次读取的本地目录文件稳定。冷启动目录不可用返回 503/UNKNOWN，已有成功读取后遇到损坏或不稳定返回 503/STALE、data=null。文件恢复后重新验证 |

### 身份判据与覆盖限制

ESE 要求曲库登记的 `tja_path` 与 ID 映射一致。OurTaiko 使用单独资源根及曲库登记的预期 SHA-256。两者都会读取实际文件字节，核对已有原始哈希、曲名、course、星数及成对的 `#START` / `#END`。Oni 和 Edit、P1 和 P2、同 course 的不同起始行分别保留。一个已验证的文件可以包含多个独立候选。出现分歧时保留块身份和 UNKNOWN 分支，等待后续证据。

CN 采用主曲库国服在架标志。接口可按目录中显式的 `regions` 成员关系过滤。0.26.6 实际曲库没有这个字段，且没有可证实 JP 成员关系的来源。真实 JP 请求因此可能返回 PARTIAL / UNMATCHED 并附 `JP_COVERAGE_UNKNOWN`，调用方应显示“覆盖不足”。测试中 JP 正例使用显式地域夹具。

歌曲的 `version` 仅证明收录。指定版本只得到收录证据时，保留 POSSIBLE 候选，谱块的 `gameVersion` 为 null。绑定源谱版本需要 `resource_metadata.tja_version` 等本实现实际读取的来源证据。未提供发布修订号或计分版本的数据保持未知。缺少原始 TJA、登记冲突、哈希不符、标题或等级不符、条件谱或未闭合块都不能给出 EXACT。仅支持本机已登记的 UTF-8/UTF-8 BOM、CP932 源文件。

## 数据来源与哈希

| 哈希对象 | 本轮实测 SHA-256 |
| --- | --- |
| 本地 `/home/sigaer/taiko/songs/song_data.json` 原始字节，2993 项 | `6c58d64c03a8f66c435bb59c82b78aa53f9966dd51fc27b190ca33b946d359c1` |
| 同目录 `song_alias.json` 原始字节，2098 项 | `0b9a201c706bb7e54ad134f51e2664db6ec5c390e7e2ec5ac99f191aac2c7aaf` |
| 同目录 `song_id2tjapath.json` 原始字节，2979 项 | `2f61e605c57c7903ea6f5b30e79d2d9a2881a9ca059178289d5323034358397a` |
| `catalog-snapshot`，对上述文件名到原始摘要的映射计算规范 JSON 哈希 | `cdc743e1f392bc97d45198afeaeeb5467b286a4db8ea288f7ac46a65f21c1df3` |
| `CatalogStore/readonly`，现有 Store 使用 profile、song_data 和 song_alias 摘要计算的搜索索引 revision | `165f4f08db49eead7e22fee1048b2f9bd5f081460a57e3b48ce77f0d4451554e` |
| 原始 TJA 示例，OurTaiko songId 1398 | `179feaea98a6c8e93907fdb10be2930c96216ee538cb2d88c0f202b58d5d2277` |
| 本次请求使用的 Adapter 与匹配模块源码组合摘要 | `eeb7ddb0b9c6db094f8aa22b8ec4fca6e9e9235578fbf103bd77df2edd6f8878` |
| R0 曾观察的 `GET /api/song_data` HTTP 响应体，仅作历史对照 | `9b4b43c3039a7733c4443fd1c9f55ac144a21aeecd6b6a5e831db005d7525389` |

ESE 注册根为 `/home/sigaer/git/ESE_autosync`，检查到本地 HEAD 为 `6b9fbfa6275d2b365d94c0feaa00e7260a01060a`。OurTaiko 注册根为 `/home/sigaer/taiko/assets/catalog_sources/ourtaiko`。运行时每项 TJA 身份以实际读取字节为准。Adapter 不走 HTTP 曲库接口。每次输出的 `dataSha256` 仅覆盖 data 对象，采用排序键、紧凑分隔、UTF-8、保留 Unicode、拒绝 NaN 的规范 JSON。服务生成的 requestId 和观测时间位于哈希范围外。

## 验证与安全审计

2026-12-01 的有界 QA 任务 `qa-4c735a9af83a` 使用私有临时 QA 目录、独立测试依赖与 pytest 禁用缓存模式。运行时没有安装新包。原 QA 目录的 ACL 不符合工具的 0700 检查，使用相同监督器、串行锁和资源限制，将证据写入临时 QA 根。最后一轮结果如下。

| 测试 | 结果 |
| --- | --- |
| Adapter 及接口契约 | 43 项通过。覆盖精确名、别名、ID、同名不同 ID/course、表里、双侧、模糊多解、空结果、区域/版本、截断、TJA 异常、目录损坏/恢复、并发换代、认证和只读性 |
| 原歌曲索引、搜索、读音回归 | 88 项通过，2 项显式选择冻结全库才运行的穷举回放跳过。客户端专用回归采用仓库 client Core 0.1.2，中心安装的 0.1.1 缺 client visibility 模块 |
| 临时真实回环 HTTP | 1 次无凭据 401，7 次授权调用均通过 R0 原始 Draft 2020-12 exchange 校验。退出时临时服务已关闭 |
| 依赖告警 | 该环境的 fuzzywuzzy 使用 Python SequenceMatcher。测试记录性能告警，未修改运行依赖 |

| 公开数据抽验 | 结果 |
| --- | --- |
| 精确名 NAKED GLOW / Oni | EXACT，songId 1156，ESE 第 21 行 |
| 别名 天竺 / Oni | EXACT，songId 1，ESE 第 20 行 |
| ID 1398 / Oni | EXACT，OurTaiko 第 19 行，原始哈希与登记值一致 |
| ID 1419，省略 course | AMBIGUOUS，返回五种难度。Oni 第 388 行，Edit 第 21 行 |
| ID 101621 / AC8 / Oni | AMBIGUOUS。目录有收录信息，登记的本机 ESE 文件缺失 |
| ID 1156 / JP / Oni | PARTIAL / UNMATCHED，JP 证据不足 |
| ID 123456789 | UNMATCHED，候选为空 |

- 单独进程在安装 Python 审计钩子后首次导入服务并执行 ID、别名和模糊请求。钩子阻止写打开、建目录、删改、建链接、SQLite 连接、启动子进程和外连；同时检查禁用的宿主模块和私有文件访问。模拟 Publication、玩家库及 Token 等哨兵文件与曲库的内容哈希和修改时间在查询前后相同。保护对象为应用可见业务写入。操作系统访问时间未纳入断言。
- 模块导入不调用 Bot 启动、`get_settings()`、数据库初始化、恢复或发布逻辑。文件模式采用 `python -B`，避免 Python 导入生成字节码。没有接入玩家读取、刷新成绩、凭据更新、Publication 或锁文件写入操作。
- 凭据只在服务端初始化时注入。先鉴权，再读取请求体。固定路由，4 KiB 请求上限，5 秒接收超时，拒绝额外参数和重复 JSON 键；同一实例同时处理一项解析。源文件按目录描述符逐级打开，禁止符号链接、隐藏组件与目录逃逸，只接受常规文件。TJA 上限 2 MiB，单个曲库文件上限 16 MiB。服务不执行调用者字符串，不获取调用者 URL，不记录请求体或 Authorization。
- 开发前辨认既有数据集时，抽样查看了公开赛事排行榜记录。它们没有进入 Adapter 输入、测试夹具或交付物；此后的验证只使用三份公开曲库、登记谱面和合成哨兵。
- 仅此接口可供未来内部调用。其余七个工具、完整解析、成绩操作、OpenClaw 注册、生产接线和部署均在本轮范围外。当前等待 Owner Review。
