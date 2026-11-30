# BOT-R1.7.3 PB Improvement Recommendation

从全部有效已玩谱面寻找值得继续提升 PB 的目标，独立于冲极、金雅入口。基线为 `46f3a73651c2de5c2af2c911cea448f48219b9bf`。生产 M0、既有四模型、原目标和 R1.2–R1.7.2 实现保持不变；新增的 **M0 + PB** 是本功能的个人预测对照，不是生产 M0 的替换。

## 实现

- `pb_prediction_r173.py`：按 canonicalChartId 从有效 PB 建池，Clear/FC/DF 不排除。复用正式 Core 的 Rating 输入、容量画像和 stable/PB 估计；每张目标及重复版本从容量与邻居移除。静态曲库、逐谱 Rating 和样本在内存复用，Core 每次重新形成排除目标后的画像。分数上限沿用 Core 的 **35 连打/秒模型上限**，不是物理绝对上限。
- `pb_recommendation_r173.py`：稳定目标与 PB 挑战分别交给原 B4 score_target evaluator。没有正向提升、超出个人证据或超过模型上限时不产生可推荐动作。全池排序后按歌曲家族去重并截断20；所有展示 A 组仍至少50% Ready-Now。
- `pb_bot_r173.py`：显式文本入口，读取与当前个人输入、正式曲库绑定的私有材料，重新验证 B4 时效并逐页重组 A 组。没有写反馈数据库、修改默认或启用生产配置。
- `evaluate_r173.py`：读取 R1.7.2 记录的不可变 Publication、冻结公共输入及已有本地 Cohort，不重新采样群体、不读取其他玩家记录、不扫描 TJA。逐谱生成当前个人预测，保留完整候选及失败原因。
- `export_excel_r173.py`：输出新工作簿，前14张工作表的数据、格式、超链接及筛选设置保持不变，追加用户指定的6张 PB 表。原文件字节不变。openpyxl 仅用于离线导出，没有增加生产依赖。

## 四种 PB 模型

| 模型 | 具体行为 |
|---|---|
| M0 + PB | 独立个人 Core 预测基线，优先选择 B4 支持的 PB 挑战；挑战不受支持时尝试稳定目标。排序优先 Ready-Now、可靠性、邻居证据，再比较提升空间。 |
| M1 + PB | 保留 M0 + PB 的动作选择；加入有较充分样本的群体偏离提示，影响排序，不改变预测分数。 |
| M2 + PB | 优先选择独立个人 stable 目标，另列更高 PB 估计与挑战证据；结合群体参考排序。不会以 Q50 覆盖个人目标。 |
| M3 + PB | 在 M2 上结合既有六维需求/能力匹配及有当前输入绑定的技术证据。专项训练否决不自动成为 PB 否决；没有个人技术前提证据时保持 unknown。 |

排序是字典序的分层决策，没有固定加权总分。可靠性0.8、邻居6个、提升分桶5,000/1,000分及 ESS 分级均为可审阅实验策略；B4 的可靠性0.6、样本、时效、上限及 stretch 门槛未降低。

ESS 继续沿用 R1.7.2 的 n≥5、ESS≥3 参考准入；新增 ESS≥30 的排序参考层，只有这一层的群体位置偏离才加入排序提示。ESS≥10/60 的敏感性结果另行输出。这不是置信区间、成功概率或已经验证的最优阈值。低样本保持可见参考；不存在的分布不补零。

## 显式候选命令

```text
推荐歌曲 试点 R1.7.3 M2 PB
推荐歌曲 试点 R1.7.3 M3 PB 2
```

仅在既有 `TAIKO_RECOMMENDATION_PILOT=1` 下，使用 `TAIKO_R173_PB_BUNDLE` 指向私有 `pb-comparison.json` 才可读取。成绩或曲库不同会拒绝材料，不能将冻结个人预测用于新输入。配置仅说明，**本轮未设置生产环境变量、未部署**。普通推荐入口不变。

## 复现与验收

在既有 memory QA 包装中分别执行：

```text
python -I scripts/recommendation_pilot/run_qa.py --r173-only
python -I scripts/recommendation_pilot/evaluate_r173.py --prior PRIVATE_R172/comparison.json --center DATA_ROOT --output NEW_PRIVATE_OUTPUT
python -I scripts/recommendation_pilot/validate_r173.py --report NEW_PRIVATE_OUTPUT/pb-comparison.json --prior PRIVATE_R172/comparison.json --qa PASSED_QA_EVIDENCE
python -I scripts/recommendation_pilot/export_excel_r173.py --original PRIVATE_R172.xlsx --report NEW_PRIVATE_OUTPUT/pb-comparison.json --output NEW_PRIVATE_R173.xlsx
```

原始成绩、完整个人预测、具体歌曲排名和 Excel 均只在仓库外私有目录。Git 仅包含通用实现、合成测试、文档和计数汇总。结果及限制见 [validation.md](validation.md)。工程验证通过，真实推荐仍待 Owner 审阅；不重复要求原25条开发集反馈，不声称泛化、接受率或真实达成率改善。
