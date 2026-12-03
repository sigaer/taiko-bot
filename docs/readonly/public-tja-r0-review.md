# Public TJA Read Access R0 · Owner Review

2026-12-01。本地候选扩展 P0.1 的 `resolve_chart`，并附上未安装的 OpenClaw 工具入口。本轮交付到谱面文件与谱块定位。后续按 `parse_chart`、`get_chart_section`、`analyze_pattern`、`search_guides`、`find_similar_patterns` 的顺序开发。生产 Bot 版本 0.26.6，核验前后主进程 PID 均为 3963635。

## 资源盘点

| 来源 | 根目录 | 普通 TJA | 总字节 | 无 Bot 登记映射 |
|---|---|---:|---:|---:|
| ESE | `/home/sigaer/git/ESE_autosync` | 2,990 | 22,379,934 | 22 |
| OurTaiko | `/home/sigaer/taiko/assets/catalog_sources/ourtaiko` | 20 | 158,042 | 7 |

无映射按实际来源及相对路径与 Bot 曲库、ESE ID 路径表交叉核对。两根内共有 3,010 个不同的原始 SHA-256。盘点包含隐藏目录，匹配大小写形式的 `.tja` 扩展名。本次没有发现 TJA 符号链接。Viewer 代码另列候补 `/home/sigaer/git/ESE`，本机不存在。生产 ESE 同步报告指向已盘点的 ESE 根。`/home/sigaer/taiko/assets/tja` 是空目录。Adapter 只配置表中的两个谱面根。

[可查询文件索引，JSONL](/home/openclaw/audit-artifacts/taiko-public-tja-r0/index.jsonl) 中每行含来源、相对路径、fileId、原始 SHA-256、字节数、修改时间、标题、谱面难度及扫描诊断。[初始清单](/home/openclaw/audit-artifacts/taiko-public-tja-r0/inventory.json) 与最后重新扫描的相对路径、大小、mtime 和内容哈希逐项一致。

## 系统账号

本机新建无登录账号 `taiko-tja-read`。使用命名用户 ACL 补齐 3,141 个目录、58 个原来不可读的 TJA，以及 P0.1 固定使用的两份原来不可读的公开曲库 JSON。第三份 JSON 已可读。另对可全员写入的祖先目录 `/home/sigaer` 单独收紧此账号的有效权限，防止此账号替换上层路径。以该账号核实两个根内全部 TJA 可打开；这些文件及树内目录的有效可写数量均为零。原 ACL 记录位于本机仅 root 可进入的审计目录。[ACL 变更前记录](/home/openclaw/audit-artifacts/taiko-public-tja-r0/acl-before.jsonl)

已有 Unix 权限仍适用。公开接口的文件选择由服务端两个固定谱面根、普通文件类型和索引身份约束；模型输入不接受路径。本轮 ACL 为现存资源设置。未来同步若重新生成仅创建者可读的目录或文件，索引会明确报来源不可用，资源同步方需要为专用账号保持读取权限。

## 工具行为

- 沿用 P0.1 的歌曲 ID、标题、别名、难度、版本判据和受认证内部 POST 接口。增加按 TJA 标题、文件名及不透明 `fileId` 查询。三个主选择器 `query`、`songId`、`fileId` 每次选一。分页使用 `offset`、`maxCandidates` 与响应中的 `nextOffset`。
- `fileId` 绑定来源、相对路径摘要及原始内容 SHA-256。同名或相同字节的不同物理文件各自保有身份。变更后请求旧 ID 返回 `STALE_FILE_ID` 且无候选；登记哈希冲突返回 `SOURCE_HASH_MISMATCH`，不把新字节附在旧 Bot 身份上。
- 文件索引在内存构建，每次请求发现新增、替换与删除的文件。按文件签名复用未变元数据，选中的物理文件重新查验。文件读取以目录描述符逐级打开、禁止经过符号链接，复核长度、设备号、inode 及变更时间。文件索引覆盖全部普通 TJA；大于 2 MiB 的文件流式计算哈希并报告谱块扫描限制。实际最大文件为 66,544 字节。
- JP 或 CN 成员关系缺失时仍能访问谱面，候选中的 `region` 保持 `UNKNOWN`。未登记文件的 Bot Song ID、游戏版本和计分版本保持 null，不推断游戏发布修订号。原文查到两个含不支持指令的文件，其中一份出现 `#SCROL`。两份均保留哈希和文件身份，返回诊断。完整节拍、计分和分歧语义留待 Parser 阶段。
- 对外响应为结构化元数据及诊断。服务的唯一业务路由是 `resolve_chart`，无原始 TJA 下载或写接口。[接口契约](resolve-chart.schema.json)

## QQ 会话与本地验证

候选桥接插件从当前 OpenClaw 运行时取得 QQ 投递目标、账号、群会话键、发送者及当前配置，注册工具时和执行前均检查，模型参数不参与身份认定。只接受已绑定的 default 账号白名单群。独立运维权限不构成调用谱面工具的豁免。Adapter 只信任经过专用 Bearer 认证的桥接调用，并再次核对场景和群 ID。无来源、私聊、非白名单群均拒绝。该约束作用于谱面工具，不撤销管理员已有的操作系统运维能力。

本地联调的群清单由现有 `channels.qqbot.groupAllowFrom` 提供，测试使用临时 Bearer 和回环端口。未来接线时，Adapter 的 `TAIKO_READONLY_QQ_GROUPS` 应由同一授权清单提供；默认空清单拒绝全部。生产侧普通成员当前工具白名单只有 `taiko_knowledge`，启用候选时还需在该普通成员工具策略中增加 `resolve_chart`。这些接线变更均待 Owner Review。[候选工具](../../integrations/openclaw/taiko-public-tja/index.mjs)

- Adapter 与接口回归 48 项通过，OpenClaw 工具授权测试 2 项通过。原 Bot 歌曲索引、搜索和读音回归 88 项通过，2 项冻结全库回放按原测试条件跳过。
- 用专用账号执行真实索引和临时 HTTP 联调。普通成员与管理员的相同模拟群请求返回相同数据摘要，管理员私聊、其他群、无凭据和缺失场景均被拒绝。未通过线上 QQ 群发送消息。
- `songId=1156, region=JP, course=Oni` 返回 NAKED GLOW 的实际谱块及 `JP_COVERAGE_UNKNOWN`。未登记的 `Anpanman Taisou -Wii4 Audio/Chart-` 既能按标题查到，也能按返回的 fileId 重查；Song ID 保持 null。
- 只读性测试禁止数据库连接、业务写入、创建文件和外连；另对全体 TJA 比较实际内容和修改时间。未更改 Viewer、业务数据库、Bot 服务或 QQ 群白名单。代码及候选插件留在本地，未部署、提交或推送。

[实库抽验记录](/home/openclaw/audit-artifacts/taiko-public-tja-r0/index-check.log) · [本地验收记录](/home/openclaw/audit-artifacts/taiko-public-tja-r0/acceptance.log)
