# PR #16 定向验收记录

本轮以实际 PR HEAD `19e6446` 继续收尾，已无冲突合入 main `e016445`（线上 0.38.1）；Owner 引用的 `531e5ce` 为更早审查点。正式产品版本为 0.39.0，12 次规则已标记 Owner Approved。生产规则与消息流程见 [唯一架构](continuous-rewards.md)。

| 范围 | 可重复命令／证据 | 结果 |
| --- | --- | --- |
| 持续目标、跨周、并发、冻结快照、延迟同步 | `qa.sh test --continuous-only`，`qa-fb230e3c6eca` | 37 项通过 |
| 双图与两种 QQ 适配器、失败和恢复 | `qa.sh test --rotation-only`，`qa-e7200297733a` | 14 项通过 |
| 推荐图、进展区分、每模块 4 行、真实送达清单 | `qa.sh test --sheet-only`，`qa-e8cd884cc51e` | 27 项通过 |
| 旧资产事务、账号撤销、原生 QQ matcher | `qa.sh test --patterns=test_vertical.py,test_qq_route.py,test_legacy_ledger.py`，`qa-b8e04ed0fb2d` | 17 项通过 |
| 正式参数、旧候选快照解释、毒化旧商店源回归 | `qa.sh test --patterns=test_reward_policy.py`，`qa-4c9da7dd0c82` | 3 项通过 |
| 原 R0 冻结报告和当时持续经济报告复现 | `qa.sh test --reports-only`，`qa-3f3819a8a899` | 原 5 份报告逐字节一致，零外部访问 |
| 最终九件商品、整套及单件购买力再生成 | `qa-aa8fd8daa2ce` | 9 件／2,180 星砂；6 次每周需 109 周，12 次需 28 周 |

合成输入均在既有 memory QA vault 内运行；没有以真实玩家数据发放测试奖励。完整集成首次检查 196 项，其中 5 个失败是测试夹具尚未包含实际送达／旧模拟 grant 缺少 batch 字段，已定向修复并通过上表相关验证。最终 GitHub Actions 会重新覆盖全部集成及报告复现，不能把首次有失败的运行标为通过。

## 原 P2 Review 证据

`test_cross_week_multi_play_never_dates_a_pb_or_crown_by_last_play` 明确构造：目标建立后周日快照仍未达成，周日发生 PB/FC，周一再玩，周二只同步一次，计数增量为 2。断言 PB/皇冠事件的 `occurred_at`、`reward_week` 均为 NULL、grade B；普通游玩事件才使用周一可信时钟和该周账户。事实与经济机会分离，因此没有把周日突破伪装成周一 A 级达成。

另有完整中间 Publication 的两周分别入账、缺链只重建观察、跨周 Hiroba 不归新周、上周单次游玩周一到达仍归上周、跳过一周后返回仍归游玩周、同谱同周唯一／下周必须新游玩的验证。线程虽然 outdated，仍需实际回复证据并解决。

## 送达与恢复证据

未发送批次不产生 `practice_target` 或 `practice_observation`。第二张失败不追加完整回执，也不创建新目标；已完成的真实结算保留。第二张 ACK 后模拟 domain transaction 中断，回执仍在；下次 Makina 请求恢复目标，不改原基线、不发额外奖励。另一项验证在同谱共享游标已推进后恢复新目标，使用该目标自己的已送达源基线回放，不回退共享游标，不重复经济入账。

同一目标跨 3 个实际送达批次后，ID、完整 spec、开始时间和 baseline 逐字节一致，只有曝光关联追加。连续换批、偏好修改、重复同步均不重置周额度。

## 实际官 Bot 与生产

本表是合成可重复验证，不等于客户端验收。Owner 反馈“已收到，一切正常”时生产仍为 0.38.1，故仅记录为原版本官 Bot 链路反馈。0.39.0 的实际两图送达、客户端反馈、真实 Makina 入账与旧资产保全须在发布后单独填写，禁止沿用旧反馈冒充。

迁移补验：旧 offered 条目必须有 RecommendationDelivered 事实才导入，开始时间不得早于真实送达；旧明确 accepted 目标保留原始 spec、baseline、开始时间。旧未送达条目仅保留历史，不成为持续目标。三项专门用例与其余跨周用例共 37 项通过。

## 最终结果

PR #16 已合并为 `4732cbdbaf5d84c5786398b4c9b5c65197959c3d`。0.39.0 真实官 Bot 双图验收通过，主页渲染回归已由 PR #18（`9d9bab05d2a986522b51737e7a2f9c8cae047328`）修复，正式运行 0.39.1，Owner 再次确认主页正常。最新 CI 为 207/27/48 项通过及原 R0 五份逐字节复现；两处 P2 Review 均以证据回复并解决。真实新增经济奖励为 0/0/0（无新的可核验游玩），原资产与历史完整保留。首次部署的额外服务重启、后续 Bot-only 修正、完整发布与可执行代码回滚见 [最终发布记录](../releases/0.39.1-makina-continuous-home.md)。
