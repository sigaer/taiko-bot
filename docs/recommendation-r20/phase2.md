# BOT-R2.0 第二轮候选验收

本轮基线为远端候选 `cf26d7a8f4b46bf198a584d8920645c3d06f2b90`。Stable PB 和 Stable FLAG 直接读取已验收组合。组合前后逐字段比较曲目、动作、证据和排序，Excel 保留原工作表。专项和皇冠分别产生新候选，继续通过现有五个 Bot 入口读取同一份私有推荐。

## 评估与输入

专项以各模型自身的 Top20 相对满成绩空间为基准，参照同版本各轴中位数定位弱项，记录两版原生画像、轴间分歧与近期实绩。Rating V1 的大歌力和 V2 的爆发分列。检索完整 V1 专项原榜、基于原生 Rating V2 的专项榜及已绑定的国行谱面时序后，按谱面和方向评估练习负荷、其他维度瓶颈及训练阶段。结构模型记录持续时长、覆盖率、恢复、节奏转换和混色段落。精度练习还需要完整判定，大歌力使用既有 20 击/秒计分上限和 V1 实绩。

皇冠按实际计数查找下一动作。FC 与 DF 分别调用既有专用能力和判定评估。Clear 使用真实魂槽、通关条件及可核验的游玩记录。每类先独立准入和排序，组合时优先覆盖不同合格类型并按候选池深度分配其余名额。

使用现有内存隔离 QA 包装运行 `scripts/recommendation_pilot/test_phase2.py`。私有回放入口为 `scripts/recommendation_pilot/evaluate_phase2.py --help`，输出需要新的私有目录。提供原有授权材料、第一轮行动回执、已提取的时序和冻结曲库索引。可选的 `--crown-observations` 接受与档案的 principal、publication、fingerprint、catalog_revision 一致的私有文件；charts 以规范谱面标识为键，值沿用现有皇冠 action、evidence 和 verified_attempt 窗口格式。本次授权回放只有累计成绩，14 张未通关谱均缺少可核验的魂槽资料。

在具有 openpyxl 和 Bot 依赖的隔离解释器中，运行 `scripts/recommendation_pilot/export_phase2.py 第二轮私有目录 第一轮私有目录` 生成七页工作簿、对照和全部分页。Owner 完成标黄的新版本行后，用 `scripts/recommendation_pilot/portfolio_owner.py portfolio.json 已填写的工作簿.xlsx 新回执.json` 导入。已有回执、历史拒绝、需调整状态与当轮数据分别保存。历史汇总能证明某项未获接受但不能区分具体处置时，历史账本保留该缺口。

## 第二轮实测

| 模块 | 动作数 | 本轮需要审核 |
|---|---:|---:|
| Stable PB | 10 | 0 |
| Stable FLAG | 10 | 0 |
| 专项 | 6 | 6 |
| 皇冠 | 6 | 2 |

共 29 张卡、32 个动作。三张原有多目标卡的生命周期各自独立。专项中有 3 张不同弱项谱面。皇冠选入 2 FC、4 DF，第一轮 6 张 DF 全部保留候选资格。PB 和 FLAG 各自的 B4 优先组有 10/10 项 Ready-Now。

第一轮 A 组接受 20/20，B 组接受 8/12。第二轮新增或实质变更 8 项，尚无新增审核。当前 A 组 20/20 通过，B 组已审 4/4、待审 8 项，组合门槛 Pending。代码与回放证据和 Owner 适切性结论分开记录。个人成绩、逐曲材料、工作簿和审核台账保存在私有交付目录。
