# R2.2 Viewer Bridge Provider

候选基线：`bf2408e846485024d8d27cefe50c597396fa3fe9`，分支 `candidate/bot-r1-algorithm-optimization`。此变更只提供独立 Viewer 后端读取 Bot 当前推荐的能力。未部署，未改变生产默认或算法。验证证据见 [validation.md](validation.md)。

## 接口与契约

| 方法 | 路径 | 成功响应 |
|---|---|---|
| GET | `/internal/v1/recommendation-portfolios/{taikoId}/current` | RecommendationPortfolioSnapshot v1 |
| GET | `/internal/v1/recommendation-portfolios/{taikoId}/batches/{batchId}/actions/{actionId}` | RecommendationPortfolioAction v1 |

路由直接挂载在 `bootstrap.create_app()` 的 **center** ASGI 服务，路径不带 `/local-api`。client 不挂载该接口。只支持 GET；没有生成、刷新、换批、曝光、管理或原始成绩接口。

`taikoId` 是 Bot BatchStore 对应的原生账号 identity，允许 `[A-Za-z0-9_-]{1,128}`，不是 QQ principal 或 Viewer 登录用户 ID。Viewer 后端应先通过自身权威身份及可见性检查解析目标 identity；不能直接把浏览器提交的任意 identity 当作获授权目标。合并账号仅支持**已经存在且身份一致**的原生 Publication/批次，本接口不会重建或刷新合并视图，也不接受合并成员输入。`batchId` 为 32 位小写十六进制，`actionId` 为现有冻结动作的 64 位小写十六进制摘要。

- [Snapshot JSON Schema](recommendation-portfolio-snapshot-v1.schema.json)
- [Action JSON Schema](recommendation-portfolio-action-v1.schema.json)
- [完整 16 项脱敏示例](snapshot.example.json)
- [单曲详情脱敏示例](action.example.json)

两份示例全部由合成输入生成，不含真实玩家成绩、标识、指纹或私人说明。JSON Schema 为 Draft 2020-12；`schemaVersion` 为整数 `1`。顶层及卡片字段关闭额外属性。

Snapshot 包含 `batchId`、`sourcePublicationId`、`sourceSequence`、`fingerprint`、`generatedAt`、`catalogRevision`、`cohortRevision` 与 `modules`。`modules.pb/flag/specialist/crown` 按固定模块顺序组织，每模块最多四项，完整批次共 16 项；顺序与 Bot 当前展示一致。候选不足、下架或已撤销时保留实际缺额，不补位、不构造目标。`generatedAt` 是冻结批次生成时间，不是 HTTP 请求时间。revision 与 fingerprint 沿用冻结存储和 Bot 的 decoded-current SHA-256 语义。

卡片直接复用 `project_viewer()`，仅将字段名序列化为 camelCase，保留完整标题、目标、分差、可选挑战、训练阶段和展示文本。不返回 `candidatePool`、`activeActions`、玩家原始成绩、其他玩家数据、轮换内部状态或内部路径。详情的 `card` 与当前折叠卡一致，其余为 `reason`、`confidence`、`summary`、`evidenceDetails`、`lifecycle`、`weakDimensions`，均复用 `viewer_detail.project_detail()` 白名单。原始 EvidenceBundle 永不返回。

## 服务认证与 HTTPS

每个请求必须带 `Authorization: Bearer <独立服务Token>`。新增配置 `TAIKO_VIEWER_BRIDGE_TOKEN` 仅存于 center 与 Viewer 的服务端秘密配置，使用 32–256 位 URL-safe 随机字符串，例如以 `secrets.token_urlsafe(48)` 生成。禁止放入浏览器代码、URL、日志或仓库，不复用 `TAIKO_VIEWER_DEVELOPER_TOKEN` 或 `TAIKO_BOT_SERVICE_TOKEN`；配置与任一上述 Token 相同会拒绝服务。认证使用恒定时间比较，拒绝多个 Authorization 头。独立 Token 只在此只读服务校验，不会被传给任何广权限服务。

center 沿用 root-owned 的 `TAIKO_RUNTIME_ENV_FILE` 加载机制，可在受限服务环境中配置该 Token；不要将它放入客户端 `.env`。不配置、格式无效或未配置已有 `TAIKO_R21_STATE` 时接口返回 503。本次只更新 `.env.example` 注释，没有设置生产 Token 或改变生产配置。状态与数据源使用现有 `TAIKO_R21_STATE`、`TAIKO_USERDATA_DIR`（默认 center/userdata）、`TAIKO_CENTER_ROOT`（曲库为 center/songs），不引入第二份业务状态。

必须使用 HTTPS。接口仅接受 ASGI `scope.scheme == https`，普通 HTTP 返回 403，无跳转，也不自行信任 `X-Forwarded-Proto`。可由 ASGI 服务器直接终止 TLS，或使用现有 TLS 代理；后者须将后端 listener 限制在回环/受限网络，明确配置 ASGI 服务器信任的代理 IP，禁止 `forwarded_allow_ips=*`，在代理中覆盖外部传入的转发头，以正确的 HTTPS scheme 传递请求。禁止公开透传本 internal 路径或在代理/access log 中记录 Authorization。伪造客户端转发头不能绕过应用检查；可信代理 IP 的边界必须由部署配置保证。这里提供接入约定，本轮未改动任何代理或证书配置，未做线上 TLS 部署验收。

Viewer 后端持有的是仅可读推荐的服务权限，其最终用户认证、账号绑定和可见性检查仍由 Viewer 执行。此接口没有面向浏览器的 CORS 授权，不提供开发者 Token fallback。Token 与服务受众边界属于服务授权；每次请求的账号与 Publication 校验由下面的 grant 完成。轮换 Token 后新请求立即生效，正在读取的请求也会在返回前复验；双方需协调替换，不支持双 Token 过渡。

## 只读授权与一致性

1. 在任何数据读取前验证 HTTPS 与专用服务凭据，按请求路径绑定目标 identity。
2. `PublicationStore(read_only=True)` 只打开已有目录和只读锁。在原生共享租约内读取、校验 manifest identity、提交记录及当前对象 SHA-256，使用与 Bot 相同的 `ScoreReadView.decoded()` 和 `digest()`。
3. 由服务端创建请求内 `ViewerReadGrant`，绑定服务认证回调、目标 identity、当前 Publication ID/sequence、decoded-current fingerprint 与原生读租约。不能由 HTTP 参数提交 grant、Publication 或成绩。读取前后均验证身份、租约、Publication、fingerprint 及服务 Token。
4. 使用 `BatchStore.current_display()` 读取最新批次，严格核对 Publication ID、sequence 和 fingerprint。已存在批次但三者任一不一致，返回明确 409，不搜索旧批次充当当前。不创建推荐批次，不补算 Publication。
5. 详情通过 `BatchStore.viewer_detail(grant=...)` 复验 grant，再与原 Bot `detail(provider, prepared)` 共用 `_visible_detail()` 与白名单投影。只接受当前批次、当前 displayIds、仍上架且未撤销的动作；候选池中其他动作、旧批次、换出动作均拒绝。不存在直接读原始 EvidenceBundle 的 HTTP 通道。

读租约覆盖整个响应材料准备阶段，阻止中途原生 Publication 切换；原生校验失败时不返回部分数据。BatchStore 使用 SQLite 只读事务，读取当前展示作为一次一致快照；其后其他 Bot 请求可能正常换批，因此 Viewer 展开遇到 404 时应重新读取 current。旧版批次缺少 displayIds 时，沿用已有 current_display 的内存投影，不写回状态。所有读取均不调用 `deliver()`。

Publication 待恢复、损坏、锁超时或源不可核验时拒绝读取；此接口不自动恢复、不采用旧数据兜底。正常写入者/运维恢复后再重试。

## 错误与客户端处理

错误体为 `{"error":{"code":"PUBLICATION_MISMATCH","message":"..."}}`。所有响应均带 `Cache-Control: private, no-store`、`Pragma: no-cache` 和 `Vary: Authorization`；错误正文不回显路径、凭据或玩家对象。框架的未知路由/不支持方法分别保留 404/405。

| HTTP | code | 含义与处理 |
|---|---|---|
| 400 | `INVALID_ID` | identity/batchId/actionId 格式无效。修正请求。 |
| 401 | `UNAUTHORIZED` | 缺失、重复、格式无效或不匹配的独立 Bearer Token。附 `WWW-Authenticate`。修正服务认证。 |
| 403 | `HTTPS_REQUIRED` | ASGI 未确认 HTTPS。修正 TLS/可信代理链路。 |
| 404 | `PUBLICATION_NOT_FOUND` | 缺少已有原生 Publication、当前对象或已有读锁，绝不进行 legacy adoption。 |
| 404 | `BATCH_NOT_FOUND` | 此账号尚无推荐批次。不触发创建。 |
| 404 | `ACTION_NOT_VISIBLE` | batchId 不是当前批次，或动作未知、换出、下架、撤销、属于其他玩家。重新读取 current。 |
| 409 | `PUBLICATION_MISMATCH` | 最新存储批次与当前 Publication ID/sequence/fingerprint 不匹配；等待 Bot 正常追赶，再重读 current。 |
| 503 | `BRIDGE_DISABLED` | 独立服务 Token/候选存储没有配置或 Token 配置不安全。 |
| 503 | `READ_UNAVAILABLE` | Publication/对象校验失败、待恢复、锁超时、存储异常或 grant 验证失败。无旧数据 fallback。 |

Viewer 遇到 409 必须清除“当前推荐”的展示状态，不能把缓存旧批次继续标为当前。不得通过此接口自动创建、刷新或换批。详情 404 应收起旧动作并重读 current，不能按 chartId 从其他批次补详情。

## 交接与复验

独立测试入口 `scripts/recommendation_pilot/test_viewer_bridge.py`，测试依赖 [requirements-viewer-bridge.txt](../../../tests/recommendation_pilot/requirements-viewer-bridge.txt)。在已有内存隔离 `run_qa.sh` 内运行候选源码和中心 Python 解释器；额外测试依赖安装到 QA scratch/独立测试环境，禁止改动生产环境。测试使用真实 ASGI 路由、原生 PublicationStore 与 SQLite，输入全为合成数据，禁止联网业务调用。

`scripts/recommendation_pilot/viewer_bridge_contract.py` 可重现两份 Schema 和两份合成示例；在同一 QA 环境中执行。`scripts/recommendation_pilot/verify_viewer_bridge_frozen.py --state <已有冻结目录> --userdata <现有userdata目录> --songs <现有曲库> --player <identity>` 对真实冻结批次执行 HTTPS ASGI 读取、16 卡完整投影/顺序及 16 详情对照，前后核对批次、Publication 内容哈希和事件数。该命令必须在 QA wrapper 内执行；不复制原始成绩，不计算推荐，不改动冻结状态；若当前 Publication 已推进，会按契约失败并要求选取与当前版本匹配的既有冻结批次。

本轮只交接 Bot 端 Provider 与契约。Viewer 接入时应实现服务端身份/可见性检查、HTTPS 内部调用、409/404 处理和初始折叠卡片交互，然后单独走 Viewer 自身测试/部署流程。本轮没有修改 Viewer 仓库、公共资源 API、中心代理写入路径，也没有部署或合并 main。
