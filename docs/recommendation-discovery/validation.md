# BOT-R1.3 定向验证

父提交：`fa31c8390004e2bddcea9f7a0e3bdb699ab6a6b3`。开始和提交前核对远端候选仍为该提交；main 为 `ed03eb65f177e93abcf964d1fe76f8f50b14b4d2`。独立候选 worktree 开发，主 worktree 的 `web.conf` 和 `v1_test_report.md` 未触碰。

## 自动化

所有 Python 经现有 memory QA wrapper 运行，测试数据为合成输入，测试禁止生产读写及网络/进程访问。

| QA run | 范围 | 结果 |
|---|---|---|
| `qa-45d415a59e91` | 一次必要跨模块集成：R1.3、M0 golden、R1.2 决策/桥接、原 Bot 命令和反馈 | 84通过，0失败/错误/隔离违规 |
| `qa-203f468d4365` | 变拍适配及边界修正后的 R1.3 相关模块 | 47通过，0失败/错误/隔离违规 |
| `qa-cc348ce4aa19` | 新增当前 PB 严格绑定、惰性60项上限和 R1.2 回退测试后的最终 R1.3 模块 | 49通过，0失败/错误/隔离违规 |

这些是不同阶段重跑，不能相加声称测试数量。最终49项包括六维11、技术16、训练10、搜索7、Bot5；原跨模块测试后未修改 M0/R1.2 算法或 host 入口逻辑。测试覆盖：

- 六维方向、同参考准确率同尺度、偏科瓶颈、不同能力容量、未知及非有限数、稳定顺序和输入不变。
- 单谱身份/星级/音符数、源字节修订、小节内12/16/24与换色、BPM/DELAY、变拍、空小节、一秒峰值、未知语义拒绝。
- 独立参考缺失/重复/过期、前提不匹配、刺激不足/超负荷分离、Rating饱和不抹除身体训练可能性、PB/全良不作技术证据。
- 原动作被否决后选入独立新谱、无触发不调用扩展池、最多读取60项、重复身份/家族/已完成目标过滤、孤立 Stretch 不能补位。
- 当前 PB 与专用个人估计不一致时拒绝，原模型输出不变；模式、分页、私有制品时效/输入版本、原五种反馈兼容。

复现命令（在候选 worktree）：

```sh
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /usr/bin/env PYTHONDONTWRITEBYTECODE=1 /opt/taiko-bot/current/bin/python -I \
  scripts/recommendation_pilot/run_qa.py --r13-unit-only
```

`--r13-only` 是必要集成入口，本轮已运行一次；不需要重新跑 Core/Node/Python 全量回归。

## 私有真实开发集重放

最终 run：`qa-1e2c26f60cf3`。使用已有授权玩家的冻结输入，禁止 DB、网络、子进程及业务文件写入；仅允许读取该玩家 Publication/快照。原评价、R1.1案例、R1.2输入和当前输入指纹一致才继续；25条按三个身份键精确关联。输出目录700、文件600，完整成绩和反馈不入 Git。

执行 `scripts/recommendation_pilot/evaluate_r13.py`，参数为 `--original`、`--feedback`、`--r12-report`、`--r12-bundle`、`--authority`、`--cohort`、`--center`、`--tja-root`、`--output`、`--player-id`。必须在 memory wrapper 下传入获授权的本机路径；报告采用独占创建，避免覆盖旧评价和输出。

- 原11个模式逐一通过真实文本桥，M0和R1.2与冻结输出精确一致。
- 原25例与七项重点完成逐项回归；已知否决不得重新出现，未知不补为正面标签。
- 3个专项、180次候选检查；28个 TJA读取，含24张新候选；无全量扫描。
- 真实替代项0；真实 A 组空，比例分母为0。正向替代路径只由独立合成证据验证。
- 743张匿名聚合全不可用；无真实分位数、个人成功率或新的数值目标输出。
- 没有将历史成绩快照计作演奏次数，没有新增兴趣/曝光模型。

公开 [comparison.json](comparison.json) 仅含数量、覆盖和实验边界。私有 Markdown/JSON/Bot预览在本机另行交付。开发集回放不等于模型预测、接受率或泛化提升。

最后仅调整 Markdown 可读性，把七项重点的完整对象拆成信号表；`qa-2d73e2649e0f` 从最终 JSON 生成 `owner-review-summary.md`，未重新读取 TJA 或评价候选。

## 保留边界

M0实现、42例基线夹具/报告、R1.1的30例Synthetic边界材料、R1.2算法/报告、Core/Rating、原 Cohort adapter、Viewer 和真实数据均未修改。生产默认 M0；只提交候选分支，无部署、main合并或Release。
