# BOT-R1.7.2 Local Userdata Cohort

本批把本地当前成绩作为候选实验的首选 Cohort 来源。Agent 743 张匿名包继续作为独立对照和缺失回退，不合并两个来源的玩家数、ESS 或分位数。M0、R1.2–R1.7.1 的实现及生产默认均未修改。

## 实现入口

- `scripts/recommendation_pilot/local_userdata_r172.py`：只读 Publication / legacy current、账号去重和快照一致性检查。
- `scripts/recommendation_pilot/population_r172.py`：调用当前正式 Core 与定数，流式生成群体输入和移除查询谱面的 Rating 对照。
- `taiko_bot/recommendation_pilot/local_cohort_r172.py`：全体与 Rating 条件分布、等权/核加权经验分位数、ESS、覆盖、皇冠已知值及敏感性对照。
- `taiko_bot/recommendation_pilot/local_evidence_r172.py`：本地优先与 Agent 独立回退，适配既有 M1/M2/M3。
- `scripts/recommendation_pilot/evaluate_r172.py`：同一最新玩家、曲库、个人预测及技术证据的 Agent-only / Local-preferred 实际模型回放。
- `scripts/recommendation_pilot/render_r172.py`：真实谱面对照、缺失恢复、完整推荐和限制报告。

这些入口用于明确授权的本地离线计算。本轮没有把其他账号成绩读入生产命令请求，也没有启用生产推荐切换。

## 数据与统计口径

每个已验证 `profile.userid` 使用一份当前完整快照。已有正式 Publication 优先，且只使用已有读锁，不恢复、不迁移。未初始化的空 store 延续正式 reader 的 legacy 语义；待提交、损坏或有残留对象的 store 不回退到旧文件。别名不会增加人数，同优先级冲突按账号隔离；冲突谱面按账号–谱面对隔离。源文件和账号不是同一计数单位。

当前正式 Rating 及 Top20 规则保持不变，目标谱面可能进入 Rating。敏感性对照对查询玩家和群体玩家同时移除该谱面后重新调用同一 Core 聚合，不修改正式 Rating，不拟合新模型。主分布与敏感性分布独立报告。

群体排除目标玩家本人。整体分布等权；相近 Rating 使用带宽 1 的紧支撑二次核 `1-(abs(r-center)/bandwidth)^2`。加权分位数采用经验逆 CDF（累计权重首次达到分位阈值），不插值。条件组的等权分位数也保留，便于检查权重影响。ESS 为 `(Σw)²/Σw²`。

缺失和零分不推断为未游玩；快照不是演奏记录，文件时间不是游玩时间。不同账号保存时间不同，不声称全站人口覆盖或实时数据。没有 Rating 的账号仍可贡献整体 PB 分布；可计算 Rating 的成绩覆盖数另有匿名汇总。

本地 n≥5 且 ESS≥3 时允许实验排序/目标上下文，其他样本保留描述并尝试 Agent 独立回退。这只是实验使用门槛，不是置信区间或个人可达性证明。CI、独立达成率与真实训练收益仍未知；不将 Q50 替换个人目标。FC/DF 继续使用原专用 evaluator，Cohort 不授予 Ready-Now。

## 验收与隐私

定向验证：

```sh
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 \
  /opt/taiko-bot/current/bin/python -I \
  scripts/recommendation_pilot/run_qa.py --r172-only
```

真实运行参数见 `evaluate_r172.py --help`。必须指定授权玩家、当前数据根、原候选报告、既有权威曲库、既有 R1.3 特征和 Agent 包；输出目录必须在源码与业务目录之外。运行时禁止 DB/网络/子进程，写入只允许私有输出目录。来源字节、当前玩家及公共输入在回放后复核。

私有材料分为 `comparison.json`（含授权玩家的推荐与个人证据）和 `local-cohort.json`（匿名聚合，不含逐玩家身份、逐玩家成绩行或目标玩家的分数位置）。两个文件都不提交 Git。Git 只保留通用代码、合成测试和必要汇总。

原25条 Owner 评价不覆盖、不重填、不作为独立效果验证。Code Validation Passed 与 Owner Acceptance 分开；实际推荐质量仍等待 Owner 决定。不部署、不合并 main、不创建 Release。
