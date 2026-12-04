# 0.37.1 推荐索引维护与请求可用性解耦

公共曲库中采集时间、`isPlayed` 等变化不再使组合推荐失效。推荐请求直接读取上一份完整索引，不比较它与当前曲库或当前算法的全局哈希，不在请求内重建，也不等待维护文件锁。原索引文件的 schema、行数、摘要和官方来源完整性检查保留，损坏文件不能作为推荐证据。

## 单一运行缓存与按谱面降级

- 可替换运行索引仍只有推荐状态目录中的 `catalog-material.jsonl.gz`。优先读该文件；不存在或损坏时，用原有不可变审核索引恢复读取。可用运行缓存不依赖审核索引或可选节奏文件同时存在。
- 更新失败不会覆盖运行索引，也不会令查询失败。可选节奏资料缺失、损坏或绑定不匹配时只撤回这部分证据。
- 生成新推荐时按当前国行上架信息过滤。新增但尚未分析的谱面暂不参与；星级、音符数或已知谱面路径发生变化的条目单独撤回。其他已分析谱面继续工作，曲名使用当前名称。
- 已冻结的玩家批次、交付记录、成绩和经济规则保持原行为。`catalogRevision` 记录所用索引的构建快照，不是当前公共文件必须匹配的服务开关。推荐算法和正式目标不变。

## 自动维护

每日歌曲更新任务在结束时调用独立的 `offline.recommendation_material` 维护入口，包括更新部分失败的情况。维护在独立进程中有界执行，超时或错误只记录告警，继续保留上一份完整索引。

优先使用显式 `TAIKO_R21_STATE`；未设置时从正在运行的 `taiko-bot.service` 读取其现有配置，包含 systemd drop-in，避免为每日任务另设一份状态路径。不会读取玩家成绩或重算玩家批次。

`portfolio.catalog_maintenance` 串行构建临时索引，逐谱面复用分析；检查文件完整性及维护期间输入是否变化，成功后原子替换。维护侧版本指纹仅记录来源、避免发布构建期间变化的输入；失败不影响读者。全部谱面分析失败时不会用空结果替换已有可用索引。

Rating 元数据和统一分数线改用已有原子 JSON 发布器，避免查询读到截断文件。每日更新无需把多份公共文件的完整字节当作查询可用性的前置条件。

手动维护或检查均应使用既有 memory 包装器：

```bash
# 只读检查：索引旧于当前曲库也允许使用。
/opt/taiko-bot/current/bin/python -I -B -m taiko_bot.portfolio.catalog_material --service taiko-bot.service
# 主动维护；维护失败仍可读取旧索引。
/opt/taiko-bot/current/bin/python -I -B -m taiko_bot.portfolio.catalog_material --service taiko-bot.service --prepare
```

部署预检只验证存在可读的完整索引，不再因曲库哈希变化阻止切换。

## 定向验收

`scripts/recommendation_pilot/test_catalog_material.py` 已通过 46 项合成测试：读取无版本门槛、无重建和无写锁；更新失败及更新竞争保留原索引；新增或变化谱面局部处理；损坏缓存回退；缺少审核或节奏文件的降级；每日任务成功及失败后的维护接线；批次、权限、轮换、专项分析和出图回归。证据：`/var/tmp/taiko-makina-qa-vault/runs/qa-fdd25f5334c3/evidence`。

已安装候选包 0.37.1 的真实 worker 使用当前公共资料和 40 条合成成绩，并在 QA 目录修改曲库采集元数据、新增未分析谱面，保持旧索引不变：成功生成 36 个候选、展示 8 项并生成 PNG，再次查询复用同一批次。索引与曲库哈希明确不一致，原有候选仍可用；未分析新谱面未被冒充已分析。证据：`/var/tmp/taiko-makina-qa-vault/runs/qa-c20dd2672dd9/evidence/runtime-smoke.json`。

候选 wheel SHA-256：`61b2be496105c4ee9d254095a98ac1b6ebf5a3db32b3efe6d02869af5c81c498`。构建、完整运行锁安装及 `pip check` 通过：`qa-cb760af4f79a`。

同一套 40 条合成成绩在 0.37.0 基线与旧索引/新曲库的 0.37.1 候选中，36 个候选的顺序、目标和动作 ID 完全相同，签名均为 `94fbf4e1779027f0f5c5d53ca3281322a85d1de251bb2134063ad8b0b2c4ab34`。基线证据：`qa-d22125e83c2c`。PR #17 的 Rating 与 Makina（含 46 项索引定向验证）CI 均通过。

## 部署

已按用户要求部署索引可用性修复 0.37.1，源码 `a52f11ad6f598985ce96c4427cf6cd790fe5da01`。通过 memory 包装运行 `TAIKO_DEPLOY_BOT_ONLY=1 bash scripts/deploy_taiko.sh 0.37.1 0`，并重启歌曲更新服务使每日维护接线生效；Viewer、公共 API、同步接收器和 Bridge 沿用原进程。标准部署证据：`qa-ba166df48306`；完整安装文件、配置哈希、原连接恢复及启动日志验收：`/var/tmp/taiko-makina-qa-vault/runs/qa-40e5caf7d946/evidence/acceptance.json`。

PR #16 的持续推荐目标及周奖励规则不在此发行版本中，仍另行评审，不合并或部署。
