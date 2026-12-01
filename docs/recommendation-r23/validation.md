# Bot 独立验证记录

2026-12-01，内存隔离 QA `qa-e515f11a657d`。基线为 R2.2 提交 `454d7837bb2b2d0a891138fd0b489ebec60f8637`。使用现有 QA 监督器及串行锁，MemoryHigh 2 GiB、MemoryMax 3 GiB。默认 QA vault 的权限与监督器要求冲突，本次使用独立 0700 vault；jsonschema 只安装于独立 QA 依赖目录。

| 命令 | 结果 | 检查 |
| --- | --- | --- |
| `scripts/recommendation_pilot/test_viewer_bridge.py` | 46 通过 | 四模块 v1/v2 白名单、样本门槛和缺项、残差正负方向、合成 TJA 经实际解析器测得 64 音和 1 次 BPM 变化、错谱来源和 B4 目标错配拒绝、皇冠独立计数、旧批次和 grant、权限与只读。 |
| `scripts/recommendation_pilot/test_unified_r21.py` | 68 通过 | PB、FLAG、皇冠、组合、已有目标保留、目录状态、生命周期、批次和 Publication。两套测试有重合。 |
| `capture_r22_contract.py`、`verify_viewer_bridge_frozen.py --r22-receipt …` | 原始与候选 HTTP 摘要相同 | 使用原始 R2.2 检出和候选代码各自挂载真实 ASGI 路由，同一组原生读租约及冻结行；完整 current 加 16 条原详情的规范 JSON SHA-256 一致。 |

## 真实冻结对照

Publication 序号 24，PB、FLAG、专项、皇冠各 4 项。逐项比较旧、新媒体类型返回的全部原字段，包括完整卡片、排序、actionId、chartId、目标和分差。候选的 16 条详情均符合 v2 Schema，证据版本均匹配冻结行。物理批次文件、Publication 指针、对应提交与当前对象的文件哈希在读取前后相同，事件增量 0。原始用户输入和逐曲成绩留在原位置。统计与摘要见 [冻结批次验收收据](frozen-comparison.json)。

- 4 条 PB 的稳定估计、V1/V2 PB 预测、残差、挑战差距与可达性、匿名群体分位数均可核验。该历史批次没有 V2 稳定估计，也没有明确的挑战选模字段，详情保留缺项。
- 4 条 FLAG 均有官方分数线来源指纹和难度适配依据。
- 4 条专项分别找到混色覆盖率、持续密集段数、短爆发组数、模型稳定练习覆盖率。旧批次没有独立冻结音符数和 BPM 变化次数。新冻结流程在已有解析输出可用时记录这些观测。
- 4 条皇冠均可核验已取得状态、目标、完成条件、本谱成绩和专用评估依据。

合成实验切换外部 Cohort 提供器的返回值，第二次读取 16 条详情与第一次完全一致，提供器调用次数为零。真实批次另在将实时 Cohort 查询、BatchStore.query 与 deliver 设为一旦调用即失败后完成二次读取。两个实验均只使用冻结材料。测试使用隔离服务凭据；公网认证与生产发布未在本阶段执行。

两套运行的测试名和计数见[独立测试记录](test-record.txt)。
