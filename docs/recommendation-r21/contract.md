# BOT-R2.1 共享契约

此页记录 R2.1 的历史行为。当前候选分支的展示、换批与刷新口径见 [R2.2 四模块推荐与验收](../recommendation-r22/validation.md)。

基线 fc0d5b4081422145e3411ca74ae05899964f3415。历史回执、R2.0 RecommendationAction 与 Core 继续作为原始依据。候选中心实例显式配置 TAIKO_R21_STATE（私有状态目录）后接管原 matcher 的无参数、换一批、刷新。单维度继续走原处理器。

* 生成器接收当前账号、Publication 与曲库。在创建或刷新时生成材料字典，其中 catalogRevision、cohortRevision、coreVersion、modelVersions、scoringAssumption 标明来源。candidatePool 是有序列表，每项为完整 plain(RecommendationAction) 外加 actionId、title、course、stars、family。actionId 从模块、谱面、kind、生命周期和数值目标确定。候选顺序提供首批和备选，冻结后保留完整 evidence。
* 批次存储模块 taiko_bot.portfolio.batch 提供 BatchStore(root, player_id)。query(snapshot_id, fingerprint, current, build, *, operation='query', eligible=None, verify=None) 原子地返回批次字典。build() 延迟产生上述材料。eligible 是当前上架 chart_id 集合或 None。operation 为 query/rotate/refresh/publication；publication 仅刷新已有玩家批次。activeActions 是完整动作列表。短缺数字在 shortfalls，按模块记录。独立可选详情接口使用内部批次与动作 ID。
* Bot 展示模块 taiko_bot.portfolio.presentation 提供 parse_request(text, aliases) 返回 query、rotate、refresh 或 None。project(batch) 返回只含展示字段的 Sheet，Sheet.action_ids 为整张图内的动作 ID。render_image(sheet) 返回完整 PNG 字节。每批一张图，同谱多目标合并，发送确认后才以整图动作 ID 记曝光。
* 账本模块 taiko_bot.portfolio.outcomes 提供 observe(current, chart_ids) -> 精简谱面观察字典，settle(batch, before, after, source_id, timestamp) -> 事件字典列表。before/after 为 observe 结果；batch 提供 deliveredActions（已曝光、含历次轮换的完整动作）、playerId、batchId。事件为 eventType、playerId、batchId、actionId、chartId、module、timestamp、sourceId、payload。存储以玩家、批次、动作、类型、来源幂等。由批次模块在同一事务落库、结算后替换，query 到同一快照不重新生成或重算。指标由 outcomes.metrics(events) 提供。
* FLAG 模块 taiko_bot.portfolio.flag_fit 提供 calibrate(snapshot, result) -> ModuleResult。输入是原算法完整可执行候选。fit 使用 snapshot.context 的独立 V2/结构资料，精确契约由该模块说明，历史目标值和旧版排序可回放。保留 B4 条件。
* Lead 独占运行时 matcher、Publication 集成与生成器。A 独占 presentation 与整图渲染，B 独占 batch，C 独占 outcomes/数据字典，D 独占 flag_fit/FLAG 对照回放，E 在独立 worktree 只读验收。QA 使用既有 run_qa.sh 包装，开发代码与派生私有制品分开。
