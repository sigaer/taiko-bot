# Viewer Bridge 验证记录

日期：2026-12-01。基线 `bf2408e846485024d8d27cefe50c597396fa3fe9`，候选分支 `candidate/bot-r1-algorithm-optimization`。

最终验证凭据：`qa-b08876cc67c8`。现有 `run_qa.sh` 串行内存隔离包装，MemoryHigh 2 GiB / MemoryMax 3 GiB，使用中心 Python 解释器。额外 `jsonschema==4.26.0` 仅安装在该次 QA scratch，退出后随 scratch 清理；未修改生产解释器。网络下载通过已确认的 mihomo HTTP 监听端口完成，未改动任何业务代理配置。

## 独立 API 与相关回归

`scripts/recommendation_pilot/test_viewer_bridge.py`：**38 项通过**，其中独立 API/授权/契约测试 19 项，原批次、投影、Publication 链路回归 19 项。

| 检查 | 结果 |
|---|---|
| 实际 bootstrap profile 分支 | center ASGI 挂载 internal 路由；client 不挂载；未导入带存储初始化副作用的 local_api。 |
| 服务认证 | 无凭据、Basic、短/错误 Token、Developer Token、重复 Authorization 均在读取前拒绝；未配置或共用广权限 Token 时关闭服务。 |
| HTTPS | HTTPS ASGI 正常；HTTP 即使带 `X-Forwarded-Proto: https` 仍返回 403。 |
| 撤销与身份 | 服务 Token 读中撤销拒绝返回；跨账号、伪造 issuer、Publication ID/sequence/fingerprint 篡改和过期原生租约均拒绝。 |
| 最新性 | Publication 推进及批次 fingerprint/sequence 冲突返回 409；没有旧批次 fallback 或自动计算。 |
| 当前展示 | 全部 16 项顺序及投影与原 Bot/Viewer 一致，所有 metadata 来自对应冻结行。 |
| 详情边界 | 16 项逐一复用既有详情投影；旧批次、其他玩家、隐藏候选、换出、下架、已撤销 action 均拒绝。 |
| 数据隔离 | 以未授权玩家字段、原始证据、私有路径及假凭据污染合成候选，均未穿透卡片/详情白名单。 |
| 物理只读 | 成功/重复读取、缺少批次/玩家、旧 displayIds 内存投影、待恢复及损坏场景均检查文件哈希不变；禁止调用 query/deliver。 |
| 原生只读模式 | 不建目录、不建缺失 lock、不获得写租约、不触发恢复。损坏源拒绝读取。 |
| 错误分类 | 缺少 Publication 与曲库存储不可用区分 404/503；拒绝响应不回显路径或私有数据。 |
| JSON Schema | 两份 Schema 自校验，合成示例及实际响应通过；额外 candidatePool/其他玩家证据字段被 Schema 拒绝。 |
| 原行为 | 原详情 provider/prepared 校验、换批、曝光幂等、旧状态、真实 SQLite 并发、原生 Publication 监视器及 Bot 两行投影继续通过。 |

两份 Schema、完整 16 项示例及单曲详情示例已由 `viewer_bridge_contract.py` 重现；公开示例使用纯合成玩家输入，不是匿名化后仍可反识别的真实成绩。

## 真实冻结批次

`verify_viewer_bridge_frozen.py` 使用 Owner 已有的 R2.2「段位样式」冻结批次与当前原生 Publication 24，只读访问原有文件。通过同一 API 工厂挂载实际 HTTPS ASGI 路由，用本次隔离服务 Token 认证，未修改任何真实 Token、配置或存储。

| 核对项 | 结果 |
|---|---|
| 当前展示配额 | PB 4 / FLAG 4 / Specialist 4 / Crown 4 |
| current 完整卡片逐字段比对 | 16 / 16，与冻结动作经原 project_viewer 投影完全相同 |
| Bot 展示 actionId 顺序 | 16 / 16，与原 project_bot 相同 |
| 单曲详情白名单逐字段比对 | 16 / 16，与原 project_detail 相同 |
| sourceSequence | 24，批次与实时原生 Publication 和 decoded-current 指纹匹配 |
| 批次 SQLite 字节 | 读取前后 SHA-256 相同 |
| 原生 Publication | committed、对应 commit 记录及当前 immutable object 字节哈希相同 |
| 新增事件/曝光 | 0 / 0 |
| 重新生成候选或批次 | 0 |

冻结 SQLite SHA-256：`22b7e78d5fb57e2ee8e972bad793bf6fb95a77863f8cca3c53a00395ef5ff051`。可提交的脱敏汇总见 [frozen-verification.json](frozen-verification.json)。原始逐曲材料和玩家数据没有复制进仓库，仍留在 Owner 原私有验收目录。

同一真实冻结核验在早期验证 `qa-67b27812d26e` 也通过；最终以 `qa-b08876cc67c8` 为准。最终日志和脱敏核验文件存放在 `/home/sigaer/taiko/qa-vault/runs/qa-b08876cc67c8/evidence/`。

## 验证边界

HTTP 测试使用真实 FastAPI/Starlette ASGI、原生租约和 SQLite，不建立公网连接。真实冻结核验读取现有 Publication 和曲库，不复制原始成绩或重建业务数据。HTTPS scheme 的拒绝行为已测试；公网 TLS、可信反向代理配置及独立 Viewer 的最终用户权限联调尚未部署验收，须在 Viewer 后端接入时按交接说明验证。

本轮未修改推荐算法、生产默认、业务数据或运行服务，未部署、未合并 main、未创建 Release。
