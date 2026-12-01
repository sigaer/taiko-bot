# 推荐结果事件与统计口径

## 实际成绩源

国行的 `runtime/player/center/update_user.py` 从 Wahlap 的 `playedRecords.scoreInfo` 读取每张谱的当前成绩。Hiroba 的 `hiroba/sync.py` 获取每谱详情，Core 的 `parser/hiroba_score.py` 转为相同的最佳成绩与累计次数结构。中心 `userdata_storage.py` 原子发布当前资料和变化行历史，Publication 标识一次提交。重复同步、用户资料更新都可能产生新 Publication。

对指定账号 2258735 的只读核查使用共享锁，仅访问当前、直接父提交和当前历史最新一份。第 24 次 Publication 有 1,490 个独立谱面，第 23 次有 1,489 个。1,489 张共有谱面均有整数 `stage_cnt`，其中 5 张合计增加 7 次，另有 1 张首次出现。最新历史有 6 个变化行。新增谱的历史累计数不能直接计入区间增量。这次核查发生在 R2.1 推荐发送之前，结果用于验证源能力。隔离 QA 凭据为 `qa-00b5cfaf394b`。

| 数据能力 | 可用范围 |
|---|---|
| 单谱累计演奏次数 | Wahlap 的字段为 `stage_cnt`。Hiroba 解析同名计数，HTML 字段缺失时解析器填 0，故只采纳两端均为正数的 Hiroba 计数。真实国行样本没有 `play_cnt`。|
| 单次演奏列表、逐次成绩、唯一演奏 ID | 上述同步写入的当前数据与差量历史均无此契约。单谱 PB、判定和皇冠保留最佳成绩或累计状态。可选 Kinoko 历史导入使用含累计字段的成绩观测与内容指纹；入库后的行缺少可核验的逐次成绩 ID 与完整覆盖标记。|
| 演奏时间 | Wahlap 的 `update_datetime` 能作为最近一次谱面活动的时间依据，须落在可信时间范围内。Hiroba 在抓取时写入时间。Publication 的提交时间、文件时间、同步时间表示观测时间。|
| 合并、手工、来源切换 | 合并内核累加成员 `stage_cnt`，手工/导入允许编辑成绩。此类来源只比较同源、同账号、同拓扑的可观察成绩。来源切换重新建立基线。|

## 事件字典

每条事件包含 `eventType, playerId, batchId, actionId, chartId, module, timestamp, sourceId, payload`。谱面使用 `song:{id}:course:{level}`。动作实例由玩家、批次和动作 ID 共同标识。同谱两个目标分别结算。事件时间是 Bot 发送确认或系统观察时间。曝光绑定生成 Publication，成绩变化绑定新 Publication。换批使用批次内轮换记录 ID，另在 payload 保留源 Publication。存储以玩家、批次、动作、类型、来源去重。

| eventType | 何时写入 | 有效信息 |
|---|---|---|
| RecommendationDelivered | Bot 成功发送的整张推荐图首次包含该动作。同一批次重复发送时逐动作去重 | 初次曝光、基线与源 Publication |
| RecommendationBatchRotated | 用户换批，存储新一轮选曲 | 轮换序号、选中状态及源 Publication |
| AttemptRecorded | 同源单谱累计数有正增量，或首现谱面有可定位在曝光后的真实活动 | sourceIntervalAttempts、postDeliveryAttempts、attempted；聚合事件可携带多次增量 |
| ScoreImproved | 同一谱面的两个可比、已知 PB 严格增长且高于此前高点 | previousPB、currentPB |
| GoalProgressed | PB/FLAG 分数提高而尚未达到目标；FC/DF 最佳成绩中的相应失误数下降 | measure、before、after |
| GoalAchieved | 已知未达的机器条件首次跨越阈值 | 两端达标状态及成绩观测、次数覆盖信息 |
| GoalSuperseded | 刷新前关闭余下已曝光动作，或下架、回执过晚 | 有成绩观测时记录状态与次数覆盖，其他情况下记录原因 |

PB 完成看稳定目标的 `high_score`；FLAG 完成看 `best_score_rank` 达到既定下一档，距离正式分数线的改善单列。皇冠按达成等级判定，DF 同时满足 FC 和 Clear。字段缺失保留未知。专项记录尝试和 PB 变化；没有机器完成条件的专项仅结算练习观察，不能据此认定训练导致提高。

## 两种次数

`sourceIntervalAttempts` 是两个可比来源快照之间的整数增量。要求同一玩家、同一来源、同一谱、非合并、两端计数有效，无计数或历史高点回退。发生回退时，回升到原高点的区间也留空。首现、歧义行、来源切换和缺少基线留空。只读取当前玩家快照及本玩家冻结的推荐谱面摘要。

`postDeliveryAttempts` 表示发送后的精确次数。推荐发送可能晚于旧快照，增量中的部分游玩也可能早于曝光。符合以下可核验条件才给出数字。

- 确认发送后获取的同源可比快照，累计数没有变化，且成绩行没有矛盾变化，可记录 0。
- 若国行最后活动位于前后两次同步之间且早于发送，则观测到的本区间增量均早于发送。最后活动早于整个比较区间时，发送后次数留空。若最后活动晚于发送、处于同步时间内且增量恰为 1，计为 1。
- 若发送后才开始整个可比来源区间，可记录整个增量。跨越发送时刻的多次增量只能由可信最后活动确认“至少尝试一次”，准确次数留空。
- 首次出现的国行谱面有非零演奏次数及可定位在发送后的最后活动，可确认尝试，不能把历史次数全部归入本批。Hiroba 仅凭抓取时间无法进行这一定位。显式刷新同一 Publication 没有新的来源观测。中间 Publication 遇到保留期缺口时保留仍可观察的成绩变化和目标完成，缺口内的次数和尝试状态留空。

## 指标分母

空分母及不可观测结果为 JSON null。报告同时输出已曝光、确认尝试、确认未尝试、尝试未知、尚未结算和观察到完成的动作数。集合单位为 `(playerId,batchId,actionId)`。

| 指标字段 | 分子 / 分母和覆盖 |
|---|---|
| exposureToAttemptRate | 确认发送后尝试过的动作 / 全部曝光动作。有未知动作时保留两个计数和 confirmedLowerBound，完整比例留空。|
| attemptsPerAction | 已知发送后次数的动作的次数之和 / 次数可确定的曝光动作数，含确认 0 次。另列覆盖及未知动作数。|
| goalCompletionRate | 确认尝试且已完成的动作数 / 确认至少尝试过的动作数。已完成但尝试未知的数量单列。未尝试、尝试未知的动作数始终同时报告。|
| perAttemptSuccessRate | 有逐次结果且达到目标的演奏数 / 有逐次结果的演奏数。目前无此成绩源，分子、分母与结果均留空。|
| pbImprovementRate | 确认尝试且观测到 PB 提高的 PB 动作 / 确认尝试的 PB 动作。|
| crownUpgradeRate | 确认尝试且达到推荐皇冠目标的动作 / 确认尝试的皇冠动作。|
| flagCompletionRate | 确认尝试且实际升级至目标 FLAG 的动作 / 确认尝试的 FLAG 动作。|

`observedScoreUpdates` 按玩家、Publication、谱面去重统计有实质成绩/累计字段变化或首次出现的推荐谱面。`pbImprovements` 用同一单位统计两端已知且提高的 PB。单纯同步时刻变化不计。`sourceIntervalAttempts` 按同一来源区间和谱面去重累计，另报可计与缺失区间数。`exactAttemptCount` 仅在所有曝光动作的发送后窗口均能确定次数时给出，同谱同区间的多个动作只计一次演奏。`exactAttemptCountAvailability` 为 available、partial 或 unavailable。动作级平均允许同一次演奏同时推进同谱多个动作。
