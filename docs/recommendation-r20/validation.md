# BOT-R2.0 统一歌曲推荐候选验收

代码验证 Passed。推荐适切性验证 Pending。Owner 验收 Pending。

候选分支为 `candidate/bot-r1-algorithm-optimization`。开发基线为远端 `2af89631fcecc7634bb357ed8c06c27da3056117`，其祖先包含 Owner 回执 `2515954bce5ccd2d1d694d7cc31b9c58386d6b07`。保留私有的 R1.9.1 总体审阅回执和逐谱校准。本轮独立审核从零开始。

| 模块 | 名额 | 本次入选 | B4 优先组 Ready-Now |
|---|---:|---:|---|
| Stable PB | 10 | 10 | 10 / 10 |
| Stable FLAG | 10 | 10 | 10 / 10 |
| Specialized Training | 6 | 6 | 本次无 A 组动作 |
| FC / DF / Clear | 6 | 6 | 本次无 A 组动作 |

32 个动作合并为 29 张卡。3 张卡同时承载两个目标，完全相同的已选谱面与动作对为零。每个模块按自己的证据排序、分页和结算。专项有 3 张不同谱面对应识别出的弱项。皇冠按现有专用评估，6 项均为 DF。Clear 需要支持下一步通关的可核验记录。

使用同一最新授权 Publication、同一国服曲库版本和 20 击/秒参考。PB 接入所有有效已玩谱面的 R1.9.1 台账。两次版本的稳定 PB 前十全部重合，目标值一致。独立比较同时核对原有数值暂停、挑战保留和简单谱面校准。专项单独报告完整 Rating V1 原榜、等量对照、R2 六维以及加入节奏后的变化。

| 验证范围 | QA 凭据 | 结果 |
|---|---|---|
| 共享契约、四模块、生命周期、授权材料、分页、接受率 | qa-fc2697728b6b | 28 个定向测试通过 |
| 最新 Publication 集成回放 | qa-7afabd888933 | 32 个动作通过核查，结束时复验成绩与曲库版本 |
| Excel 导出与回读 | qa-57a3ed2caa9c | 七页、32 行审核项与回放逐项绑定 |
| 独立只读检查 | qa-54a96ee094f0 | 实际 Publication、官方分数线、历史 PB、所有 14 页 Bot 输出及 Excel 一致 |

## Bot 入口

候选中心 Bot 以 `TAIKO_R20_PORTFOLIO` 显式指向私有 `portfolio.json`，或指向按授权账号摘要存放材料的目录。生产配置保持原值。复用原有推荐 matcher 和访问授权，验证账号、Publication、当前成绩和曲库摘要，以及适用的个人证据有效期。当前成绩或曲库变化时需要基于新版本刷新材料。查看入口为 `推荐歌曲`、`推荐歌曲 PB`、`推荐歌曲 FLAG`、`推荐歌曲 专项`、`推荐歌曲 皇冠`。翻页可追加 `第2页`。

## 私有材料与复核

在现有 memory QA 包装下运行 `scripts/recommendation_pilot/test_portfolio_r20.py`。同目录的 `evaluate_r20.py --help` 列出重放所需的既有授权数据、R1.9.1、R1.9、PB 与 Cohort 台账。对当前已审谱面的同输入回放可追加 `--owner-regression`。程序读取私有材料并输出到一个新的外部私有目录，使用已有 Wahlap 官方曲目与难度权威、预提取节奏特征、本地群体统计与单独存放的 Agent 补充统计。

使用具备 Bot 依赖和 openpyxl 的隔离解释器运行 `export_portfolio_r20.py 私有目录`。Owner 在 Owner Acceptance 页为具体动作填写 verdict。使用 `portfolio_owner.py portfolio.json 已填写的工作簿.xlsx 新的审核结果.json` 回读。导入会核对推荐版本、歌曲、动作、目标及状态，并将调整意见保存在私有目录。

A 组要求 20 条中至少 12 条明确接受，B 组要求 12 条中至少 6 条明确接受。准确率为接受数除以已审核数。ADJUST 计入已审核，修订后的动作另行接受。未填满、未评完时，对应的组合门槛保持 Pending。两个组本次已审核均为 0，接受率尚不可计算。
