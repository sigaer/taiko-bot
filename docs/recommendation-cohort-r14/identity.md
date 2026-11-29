# R1.4 谱面身份与 Revision 对照

映射逐谱执行，未通过的行不影响其他谱面。曲目名称不参与确认。

## 可复算来源

Agent 源码固定于 `1581c0fec9cdb995fc7fa31579897667b15bcc78`：

- [identity41.py](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/experiments/r4.1-full-population-recommendation/identity41.py)：物理 Revision、ledger 回退和计分身份的完整定义。
- [R2.1 identity.py](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/experiments/r2.1-guide-chart-alignment/identity.py)：课程 3/4/5 对应 `Hard/Oni/Ura`。Bot 本地课程 5 的 `Edit` 名称不能直接代入 Agent 哈希。
- [R5.1.3 run.py](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/r5/calibration513/run.py)：导出保留冻结审计的身份和 Revision，并检查群体记录身份一致。

物理 Revision 是对 `[课程枚举, 课程编号, 全文件保守结构行]` 的 SHA-256；结构行包含所有课程、注释和未知指令，排除生产者明确列出的标题等元数据和 OFFSET。它不是单课程音符时间轴哈希。计分身份进一步绑定 `[Revision, CN-frozen-R3-ruleset, [initial_points, ok_points, tenjo_score, max_combo]]`。

生产者未取得原始文件时，另使用 `['ledger', 原始字节大写SHA256, 课程枚举, 课程编号]`。适配器分别复算两个分支，不把 ledger 当成已解析音符。

## 本轮解决的确定性差异

当前本地 ESE 文件新增了 `TITLEZH`、`TITLEZH_TW`、`SUBTITLEJA`、`SUBTITLEZH`、`SUBTITLEZH_TW` 翻译字段。Agent 的保守哈希没有忽略这些字段，因此不能直接比较当前 Revision 字符串。

适配器最多比较这五类非演奏元数据的 32 个删除组合，仅允许在课程块之外删除，只有结果**精确等于导出的 Agent Revision** 才认可等价。不删除注释、未知指令、SCORE、音符、BPM、SCROLL 或课程边界。每行记录实际投影字段、本地完整 sourceHash、本地 chartRevision、Agent Revision 和采用的方法。计分身份还必须单独精确重现。

这不是模糊匹配，也不意味着删去元数据后的文件被写回。源文件始终只读。音频与 OFFSET 同步等价性不在该生产者 Revision 的证明范围内。

## 真实覆盖

仅按 743 条导出记录和既有歌曲路径映射读取 638 个不同 TJA 文件，未遍历曲库、未提取全库技术特征。

| 检查 | 通过 | 未确认 |
|---|---:|---:|
| 当前国行权威 Canonical Chart ID | 743 | 0 |
| 精确 Agent Revision 等价 | 467 | 276 |
| 精确 Agent 计分身份 | 467 | 276 |

467 条均通过翻译元数据投影后精确哈希匹配。其余 276 条保留独立 Revision，无法在缺少生产者源文件的情况下区分注释、其他元数据或音符时间轴变化，禁止猜测。

重点回归：`song:736:course:5` 和 `song:1100:course:5` 通过；`song:60:course:4` 未确认；`song:1450:course:5` 不在本次 743 条导出中。身份通过仍需 Rating、成绩和统计语义通过，不能直接视为可用 Cohort。

## 验证与后续

11 项合成定向测试覆盖：完整身份、课程枚举、允许的元数据转换、音符/时间/未知指令保护、ledger 字节绑定、计分冲突、源哈希错误、单谱局部隔离。测试不读取真实成绩或曲库。

剩余 276 条需要生产者对应源文件或可复算结构绑定制品。已确认 467 条无需等待整包一致。真实映射 JSON 与输入哈希在本机私有验收目录保留；Git 只保存通用实现、测试和聚合数量。
