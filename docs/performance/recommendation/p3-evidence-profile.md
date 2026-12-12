# P3-2A 评分证据构建与冻结

基线为 P3-1 `c0510e86509e705be47cdfa8f58ee612f4ab62d4`。本轮只增加 QA 测量，未改生产代码。本地没有中心机的私有节奏制品和只读成绩快照。[P3-0 的 7.21、7.63、7.07 秒](p3-neighbor-demand.md)仍是中心机的合计值，下面的合成比例不能直接乘到这三个数上。

## 测量边界

[score_charts](../../../taiko_bot/portfolio/score_inputs.py) 在父进程收到分组结果后执行列表构造。原 `score_inputs.replace` 计时覆盖 ChartContext 构造、递归冻结和最后一次 PlayerSnapshot 构造。Python 调用前已求值 `plain(c.evidence)` 和字典合并，故这两步不在原计时器里。子进程精修、pickle 和反序列化也不在其中。

此次 `attachment` 从 _decisions 返回后计到快照构造完成，含上面两步，不含返回后局部变量析构。原口径可取 chartReplace + snapshotReplace。time 模式在每张谱面和指定分支边界取时间，不给每次递归调用加计时器。计时期间保留原 GC 状态，记录三代回收的次数、暂停和收集数。暂停计入进程总时间，单独从各分支扣除。回收恰好发生在某个分支里，不能据此判定该分支引发了全部回收。

## 合成回放结果

CPython 3.11.18，NumPy 2.4.6。每个规模构造一批固定的 V1/V2 模拟预测，运行原 _decisions 的分组、校准、节奏匹配、目标选择及精修。每轮复用该批原始决策，计时外先执行一次 gc.collect()，然后交错运行三对无探针与计时回放，最后独立计数。各规模 7 次冻结结果全部按字段顺序展开并核对 SHA-256。此处是合成证据的独立回放，未模拟生产预测字段的全部分布、进程通信和长驻堆状态。

下表为三轮计时平均值，单位为毫秒。分支数据扣除 GC 后互斥。百分比按未舍入数据计算。

| 项目 | 270 张 | 1,368 张 | 大样本占比 |
|---|---:|---:|---:|
| GC 暂停 | 212.12 | 1,899.81 | 42.04% |
| decision.personalRhythm | 101.23 | 622.88 | 13.78% |
| personal_rhythm | 97.02 | 580.81 | 12.85% |
| decision.quality | 105.96 | 683.70 | 15.13% |
| prediction | 57.31 | 395.27 | 8.75% |
| plain 原证据展开 | 1.92 | 9.86 | 0.22% |
| 其余分支、外层构造及计时残差 | 58.38 | 326.67 | 7.23% |
| **计时合计** | **633.94** | **4,519.00** | **100%** |
| 无探针对照均值 | 559.10 | 4,132.75 | — |

大样本三轮总计 4.630、4.600、4.327 秒，GC 分别为 1.895、1.960、1.844 秒。每轮第 0、1、2 代分别收集 2,606、236、5 次，第 2 代平均耗时 1.694 秒，三代 reported collected 均为 0。此处只统计循环 GC，不能推断没有对象释放。计时组均值比无探针组高约 9.3%，包括探针成本和运行波动。不可把 GC 暂停视为可直接消除的耗时。

| 逐谱独立遍历证据根 | 270 张 | 1,368 张 |
|---|---:|---:|
| 预计 freeze 访问次数 | 865,968 | 5,322,155 |
| 映射构造数 | 67,470 | 368,101 |
| 列表 / 元组访问 | 38,600 / 112,744 | 222,174 / 670,208 |
| 叶值 | 647,154 | 4,061,672 |
| 容器总访问 / 逐谱唯一数之和 | 218,814 / 173,520 | 1,260,483 / 1,006,951 |
| 同一对象重复访问 | 45,294 | 253,532 |
| 两处节奏根内容相等但对象不同 | 270 | 1,368 |

count 模式独立按 freeze 的容器语义遍历输入图，已冻结映射直接停止，未持有跨谱对象地址。重复访问含重复子树内的所有容器。唯一数只在每张谱面内部按身份计算，映射数对应原实现中应创建的 FrozenMapping 实例，未计 record 或 snapshot.context。equalCopy 使用 Python 相等性，只是诊断信号，不能用于直接替换原对象。

[select_targets](../../../taiko_bot/recommendation_pilot/target_engine_r19.py) 将 fit 写入 personalRhythm。[refine](../../../taiko_bot/recommendation_pilot/target_acceptance_r191.py) 对 previous 深拷贝，随后 _score_context 又将原 personal 写入 personal_rhythm。两处合计 1.204 秒，保留一份仍要付出首次冻结的成本。按 id 缓存无法自动合并已经分离的两棵根。优先验证两条路径在真实输入上是否始终同源、是否会发生后续修改，以及仅共享已冻结分支的收益。GC 另做有边界的对照，纳入后续请求、延后回收与峰值 PSS，避免只把暂停移出计时区间。不建议全局关闭 GC。

## 复现

在仓库根目录，使用已安装项目依赖的解释器执行合成回放。

```bash
python -m scripts.recommendation_pilot.benchmark_evidence --charts 270 --rounds 3
python -m scripts.recommendation_pilot.benchmark_evidence --charts 1368 --rounds 3
```

本地 270 张摘要为 `24401cc0a1ee134e4c78173aa40de35e4ae8f7953339303e9dd9c2e46d6e66b4`，1,368 张为 `355edfe0a2e8ad6f40a13d0f00ddf9ef42798d8802c6a49d7362624dfbd3659b`。86 项定向回归通过，覆盖对象独立性、异常清理、计时分区、分离的计数模式和隔离计算进程回放。

中心机应固定 P3-1 同一份算法代码作无探针对照。以下从本次候选根目录执行一次。两次 QA 各自封存输入，跨次先核对成绩规模、候选数和公共制品版本，逐次在各自封存输入内比较。

```bash
git worktree add --detach ../taiko-p32-control c0510e86509e705be47cdfa8f58ee612f4ab62d4
for mode in time count; do
  rounds=3
  if [ "$mode" = count ]; then rounds=1; fi
  /usr/bin/python3 /home/sigaer/taiko/taiko-forum/scripts/memory/qa_vault.py \
    --vault-root "/var/tmp/taiko-p32-$mode" -- \
    /opt/taiko-bot/current/bin/python -I -B \
    scripts/recommendation_pilot/benchmark_material_reuse.py \
    --baseline ../taiko-p32-control --samples 2 --rounds "$rounds" --profile-evidence "$mode" || exit 1
done
```

输出 evidence-time.json 和 evidence-count.json。查看 measurements 中候选端的 evidence，先核实 charts、memory.maxChildren 和完整材料及展示对照，再取 exclusiveNs（纳秒）和 gc。spans 是嵌套累计值，不可相加。chartShell 和 decisionShell 含外层构造及分支调度，assembly 含字典合并、列表构建和未单列开销。count 的 branches、totals、rhythmPairs 只用于分析工作量。若需要两端同探针，可加 --profile-both。与通用 --profile-stages 分开运行。
