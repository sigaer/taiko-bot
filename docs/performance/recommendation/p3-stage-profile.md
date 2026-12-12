# P3-0 推荐计算分阶段计时

基线为 0.45.0 发布提交 `f6e324a9b29e08d03463c6b7f429e495cdf3b91f`。本轮只修改 QA 脚本及测试，无需更新 Bot、配置或制品。未改推荐规则、并行度与阈值。

## 中心机配对回放

在已安装 0.45.0 依赖的中心机、候选检出根目录运行。M0 使用独立干净检出。以下沿用已有内存 QA 包装和已登记账号只读抽样，不能保证不同日期抽到相同的账号或成绩版本。

```bash
git worktree add --detach ../taiko-p3-m0 f6e324a9b29e08d03463c6b7f429e495cdf3b91f
/usr/bin/python3 /home/sigaer/taiko/taiko-forum/scripts/memory/qa_vault.py \
  --vault-root /var/tmp/taiko-p3-profile -- \
  /opt/taiko-bot/current/bin/python -I -B \
  scripts/recommendation_pilot/benchmark_material_reuse.py \
  --baseline ../taiko-p3-m0 --profile-stages --samples 2 --rounds 3
```

输出 `QA_EVIDENCE_DIR/stage-profile.json`。两端在导入 NumPy 前设置单线程 OpenBLAS。每个样本第一轮重新启动两端工作进程，后两轮复用工作进程，轮流交换样本顺序和两端先后顺序。第一轮不清系统文件缓存。每次比较全部候选字段、顺序、首屏、已持有展示和两轮换批投影。未比较 PNG，未计入实际 QQ 传输和奖励结算。未加参数的原回放路径保持原有行为。

## 读数与限制

- `seconds` 是进程往返墙钟，包含启动、协议与传输。M0 不插入阶段计时，候选端额外包含加载探针、统计和回传开销。比较优化速度时应另跑无探针的配对测试。
- `cpuSeconds` 含已回收子进程。每 300 ms 从驱动进程采样计算进程和直接子进程的 PSS。查看 `memory.samples`、`missed` 和 `peakPssKiB`，空值表示没有成功样本。瞬时峰值可能漏采。
- `stages.parent.spans` 和 `children[].spans` 按进程记录调用次数、包含子调用的 wallNs、扣除直接计时子调用的 selfNs。selfNs 仍包含未插桩代码和部分计时开销。不可把嵌套时间相加。score_inputs.replace 包含对象构建及冻结。execute 不含最终 JSON 输出。
- `children` 以启动时刻排序，startNs 和 endNs 共用父进程计时原点。用最晚 endNs 定位拖慢批次的进程，再看该进程的 splits、cpuNs 与 spans。split.index 对应按名称排序的分组位置。并行墙钟以父进程 scoreSplits 为准。transfers 记录各次 pickle 操作的字节数，时间在 pickle.dump 和 pickle.load 下，不含最终 flush。
- `fallback=true` 表示并行路径异常，子进程数据可能只含已完成的分组。串行重算与失败尝试不得合并分析。生产对照应确认四个子进程、无回退、节奏匹配有调用、完整材料与换批一致。每个子进程只向匿名文件写入计数、大小、分组序号和时间。

## 本地合成校验

从根目录执行 `python -m scripts.recommendation_pilot.profile_synthetic`。固定随机种子 123，1,368 张谱面，1,150 个曲族，四组划分、两组残差模式。串行执行三对交错回放，校验每张谱面的校准和节奏匹配输出。跳过 V1/V2 预测、真实候选选批和绘图，不能外推生产耗时。

本地 CPython 3.11.18、NumPy 2.4.6 三对回放，单位为秒。各列阶段为包含子调用的累计时间。

| 轮次 | 未插桩 | 插桩 | 距离向量 _vector | 差异说明 _explain_many | RhythmProfile.match |
|---|---:|---:|---:|---:|---:|
| 1 | 7.288 | 7.801 | 1.707 | 3.280 | 4.052 |
| 2 | 7.323 | 7.532 | 1.658 | 2.700 | 3.801 |
| 3 | 7.389 | 7.552 | 1.633 | 3.224 | 3.929 |

六次输出 SHA-256 均为 `02e20fc70eee9ce7d03cc3f504a2a3fabd2abe3b43aa4cc603a0f89c7931dab2`。差异说明是下一步值得验证的热点。当前 nearest 在缓存未命中时可为 48 个邻居生成解释，调用方只取前 24 个，节奏匹配还会按半径过滤。应在中心机复核最慢组，再评估按需生成解释，保持同距顺序、独立可变副本和缓存命中行为。

本地 77 项定向回归通过，覆盖串行、模拟 2/4 进程调度、异常回退和固定候选的双进程协议回放。未接入中心机私有输入。
