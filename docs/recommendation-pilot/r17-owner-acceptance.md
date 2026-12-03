# BOT-R1.7 真实推荐验收入口

本轮使用当前有效 Publication，重新执行原 M0、R1.6 的 M1/M2/M3 及个人 Core 预测。候选算法、正式 Rating、Cohort 和 B4 门槛保持原实现；R1.3/R1.4/R1.5/R1.6 冻结文件没有改写。生产默认仍为 M0。

本文件只保存流程、验收状态和聚合信息。个人成绩、玩家标识、Publication 标识、目标、完整推荐和评价关联键仅保存在仓库外的本机私有交付目录，不能提交 Git。

## 阅读顺序

本机私有目录：`/var/tmp/taiko-bot-r17-20261130/final/`。

1. `score-update-diff.md`：R1.6 原 Publication 到最新 Publication 的实际观测更新、PB/皇冠/Rating/六维和原推荐目标完成变化。文件时间不解释为游玩时间。
2. `real-song-recommendations.md`：所有入口、四个模型的真实 Top20，包括歌曲入口、星级、PB、皇冠、原目标、独立日常建议、群体参照和 A/B/C/D 分组。
3. `detailed-score-analysis.md`：新一批真实谱面的逐模型详细分析，包括个人预测证据范围和谱面结构。已评价的原25张谱面不纳入这批新评审。
4. `before-after.md`：相邻快照下同一 M0 的对照，以及冻结 R1.6 与当前输出的对照；后者同时包含证据刷新，不能全部归因为成绩更新。
5. `owner-acceptance.md`：可填写的逐案例评价和模型整体验收表。
6. `comparison.json`、`latest-player-intelligence.json`：完整私有派生结果及来源绑定；没有复制原始成绩记录。

## 验收规则

- 分别判断整体合理性、目标、技术适配、训练价值和尝试意愿。空白保留为未评价，不补默认标签。
- A 组必须有原专用 evaluator 证据；最终 Ready-Now 至少占一半，空组合法。群体分位数不能单独授予 Ready-Now。
- B 是有具体收益且有 ready/stretch 证据的非 A 动作；C 需要明确长期目标和路径；D 仅表示可用谱面的自由探索。未知具体目标不会因此变为可达。
- 同谱未进入 M0 Top20 时，可查看原生成器完整候选池中的目标；这是旁列对照，不改变 M0 的最终清单。
- 只有独立个人预测证据满足 B4 时才出现日常建议。群体 Q25/Q50/Q75 不是个人成功概率，也不是下次成绩预测。
- 原25条仅为历史开发集，不重新填写，不用其重放结果宣称泛化或接受率提升。
- 测试通过不代表推荐胜出。Owner 明确认可真实结果前，不进入有限用户试用。

## 状态

| 状态 | 结果 |
|---|---|
| Code Validation Passed | 详见 [定向验证及限制](r17-validation.md) |
| Real Recommendation Review Pending | 等待 Owner 查看本机私有材料 |
| Owner Accepted / Rejected | 尚未决定；没有默认接受任何模型 |

不部署、不合并 main、不发布、不修改生产配置或业务数据。本轮结果是验收候选，不是效果结论。
