# 练习强度递增验证

本文记录上一版 `038e361` 的设计与验收。当前方案见[四模块联合选曲与 60 人回放](makina-practice-intensity-v3.md)。

候选分支 `fix/practice-intensity-order`，基线为线上 0.45.0 的选曲代码，未切换生产默认。

## 比较范围

固定玩家成绩、曲库、候选、练习方向和展示历史，比较 Bot 实际展示给玩家的每个位置。轻松、均衡、挑战按此顺序，已知指标只可持平或上升。缺少合适备选时允许相同。不同玩家、换批前后、成绩更新前后的推荐不能直接套用这项保证。练习目标难度也不能直接换算成一次游玩的达成概率。

1. 共用原有的准入、方向配额、上下架过滤、轮换和跨模块去重结果。调节强度时保留该位置的展示历史分组，不把基础探索换成专项训练。
2. 只比较使用同一指标且分级情况一致的候选。已有分档和数值必须同时满足方向约束，至少一项严格变化。无法比较时保留原目标。缺少分级的目标不会被计入进阶档。
3. 轻松优先调低偏难的目标，挑战优先调高偏易的目标。可替换目标按原偏好权重优先补缺，同等条件沿用生成顺序。每个模块每个方向最多替换半数名额，向上取整，少于两个名额的预算按两个计算，实际替换不超过可用席位。逐次复查可练性、徽章挑战上限与曲族冲突。
4. 若有双向可用备选，均衡保留原组合。若原组合已在一端，且能连续完成至少两次单向替换，取有数值依据的中间步骤作为均衡。仅有档位时保留原均衡组合。
5. 沿用原偏好存储和已送达清单。新算法仅在生成新清单时参与选曲，既有成绩、目标值、奖励、当前进度和 Viewer 接口均不变。

| 模块 | 直接比较的指标 |
| --- | --- |
| PB | 目标与 V1 稳定估分之差占分数上限的比例。无稳定估分时单独比较相对当前 PB 的提升量占上限的比例 |
| FLAG | 徽章适配档与分差占上限的比例。缺少该比例时，单独比较分差占已核验目标线的比例 |
| 专项 | 训练阶段和个人相对负荷 |
| 皇冠 | 同目标比较。FC 看不可数与连击差，DF 看可数和占比，通关看魂槽差比例 |

## 同输入对照

在具备 Bot 依赖和基线 Git 提交的工作区运行 `python -B scripts/recommendation_pilot/replay_practice_intensity.py`。脚本固定提交 `2e7e448ae712528668c4492928491f76ea9856e1`，逐文件校验两份旧版选择代码的 SHA-256。原有更早的 M0 夹具及其 36 组默认行为对照保留。

合成场景采用固定随机种子，五种方向各 20 组。各模块预先给定从低到高的难度序号，再生成相应指标并打乱顺序。引入跨模块重复曲族、上一批展示历史和失效候选。按最终展示目标的序号总和比较相邻强度。只要有一对下降，即记为倒挂。

| 相同输入 | 严格递增 | 有持平且无倒挂 | 倒挂 |
| --- | ---: | ---: | ---: |
| 线上基线，整批 | 27 | 5 | 68 |
| 新版，整批 | 100 | 0 | 0 |
| 线上基线，分模块 | 46 | 209 | 145 |
| 新版，分模块 | 400 | 0 | 0 |

另见[边界测试](../tests/makina/test_practice_intensity.py)，含未知、冲突、稀疏、逆序、混合展示历史及不同配额。本次无玩家实绩统计，以上比例只描述这套合成输入。

## 定向回归

共 108 项通过。复跑时在仓库根目录使用已安装 Bot 依赖的 Python，临时目录只存合成测试材料。跨版本验证可将 `TAIKO_QA_0444_PYTHON` 设为已安装的 0.44.4 解释器。

```bash
export QA_RUN_TMPDIR="$(mktemp -d)"
export QA_EVIDENCE_DIR="$QA_RUN_TMPDIR"
export PYTHONPATH="$PWD:$PWD/tests/makina:$PWD/tests/recommendation_pilot"
python -B -m unittest test_practice_intensity test_recommendation_preferences \
  test_viewer_contract test_batch_r21 test_r3_display_capacity test_rotation_route \
  test_precompute_settlement test_precompute test_recommendation_rollback \
  test_presentation_r21 test_unified_publication_r21 test_flag_fit_r21 test_portfolio_crown
```
