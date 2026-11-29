# BOT-R1.1 新增合成 Owner Review

30 个新增合成比较案例，均待人工评价；不重提原185条已评价记录。每个案例只需给出整体偏好与问题说明。

各模型使用相同 Core 候选。目标和估计证据是合成情景输入，不表示真实预测效果。M0 维持默认。

模型格：排序 · 建议分数（或类型） · 动作评价 · 是否进入 A。每5条为 Bot 实际一页，逐页独立重算 A 门槛；空组允许。

M0 为原结果，没有新增动作评价。Ready-Now 不保证成功。完整输入、分位数、证据和各模型输出见 owner-review.json。

## 1. r11-low-supported-score

比较原目标、Daily/Progress/Stretch 的明确性及准备程度；估计值是合成输入。

合成 Rating：3.6187；六维参考：rating。

精确评价关联键：`9ca5d571773170170f5d1c813d729e16e93268b2db5f956bf47c4284b7f89e22`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 721000 | 731000 | #4 · 731000 · 原结果 | #4 · 731000 · Ready · A | #4 · 731000 · Ready · A | #5 · 731000 · Ready · A |
| Synthetic 1 / 4 | 700700 | 730700 | #5 · 730700 · 原结果 | #6 · 730700 · Stretch | #5 · 725700 · Ready · A | #4 · 725700 · Ready · A |
| Synthetic 31 / 4 | 721700 | 731700 | #6 · 731700 · 原结果 | #5 · 731700 · Ready · A | #6 · 731700 · Ready · A | #6 · 731700 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 2. r11-low-high-target

原目标高于个人合成 PB 估计，检查降低后的具体动作及其证据是否合理。

合成 Rating：3.6187；六维参考：stamina。

精确评价关联键：`721acde4151480e4e443383002aead390f0cce52826bd4280d21069887bf2e97`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 47 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 32 / 4 | 722400 | 792400 | #4 · 792400 · 原结果 | #4 · 792400 · M0回退 | #4 · 737400 · Ready · A | #5 · 737400 · Ready · A |
| Synthetic 2 / 4 | 701400 | 771400 | #5 · 771400 · 原结果 | #5 · 771400 · M0回退 | #5 · 726400 · Ready · A | #4 · 726400 · Ready · A |
| Synthetic 1 / 4 | 700700 | 770700 | #6 · 770700 · 原结果 | #6 · 770700 · M0回退 | #6 · 715700 · Ready · A | #6 · 715700 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 3. r11-low-low-target

原目标仅高于 PB 100 分且玩家 PB 超过 Cohort Q75；检查是否仍然过低。

合成 Rating：3.6187；六维参考：speed。

精确评价关联键：`b1e48be1906b019e16bf03ad56bd7b3006f6289bfa38187ed3bad2006691c711`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 47 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 32 / 4 | 722400 | 722500 | #4 · 722500 · 原结果 | #5 · 722500 · Ready · A | #4 · 722500 · Ready · A | #5 · 722500 · Ready · A |
| Synthetic 2 / 4 | 701400 | 701500 | #5 · 701500 · 原结果 | #4 · 701500 · Ready · A | #5 · 701500 · Ready · A | #4 · 701500 · Ready · A |
| Synthetic 1 / 4 | 700700 | 700800 | #6 · 700800 · 原结果 | #6 · 700800 · Ready · A | #6 · 700800 · Ready · A | #6 · 700800 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 4. r11-low-lopsided-speed

检查速度需求偏科和未玩谱面的匹配解释；没有个人 HS 偏好证据。

合成 Rating：3.6187；六维参考：rating。

精确评价关联键：`593cdddb376dcdc179f981d00b6d5bb25c2c2e9c2f982c4856c310dc3f7e2b48`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 721000 | 731000 | #4 · 731000 · 原结果 | #4 · 731000 · Ready · A | #4 · 731000 · Ready · A | #5 · 731000 · Ready · A |
| Synthetic 1 / 4 | 700700 | 730700 | #5 · 730700 · 原结果 | #6 · 730700 · Stretch | #5 · 725700 · Ready · A | #4 · 725700 · Ready · A |
| Synthetic 31 / 4 | 721700 | 731700 | #6 · 731700 · 原结果 | #5 · 731700 · Ready · A | #6 · 731700 · Ready · A | #6 · 731700 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 5. r11-low-family-diversity

检查同家族谱面是否挤占优先尝试列表，以及质量与多样性的平衡。

合成 Rating：3.6187；六维参考：stamina。

精确评价关联键：`d9c8438c81f911cee7c00917d5bf386f1fd79b9d7f5d095d9b1445318c83d4f5`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 47 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 32 / 4 | 722400 | 732400 | #4 · 732400 · 原结果 | #4 · 732400 · Ready · A | #4 · 732400 · Ready · A | #5 · 732400 · Ready · A |
| Synthetic 2 / 4 | 701400 | 731400 | #5 · 731400 · 原结果 | #6 · 731400 · Stretch | #5 · 726400 · Ready · A | #4 · 726400 · Ready · A |
| Synthetic 1 / 4 | 700700 | 710700 | #6 · 710700 · 原结果 | #5 · 710700 · Ready · A | #6 · 710700 · Ready · A | #6 · 710700 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 6. r11-low-small-cohort

有效样本量不足，检查精确保留 M0，不展示假可靠群体证据。

合成 Rating：3.6187；六维参考：speed。

精确评价关联键：`884ac085f77211ddc74ed295fc90b592144018c013c1c1206575f727d92b5d0a`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 47 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 32 / 4 | 722400 | 732400 | #4 · 732400 · 原结果 | #4 · 732400 · M0回退 | #4 · 732400 · M0回退 | #4 · 732400 · M0回退 |
| Synthetic 2 / 4 | 701400 | 731400 | #5 · 731400 · 原结果 | #5 · 731400 · M0回退 | #5 · 731400 · M0回退 | #5 · 731400 · M0回退 |
| Synthetic 1 / 4 | 700700 | 710700 | #6 · 710700 · 原结果 | #6 · 710700 · M0回退 | #6 · 710700 · M0回退 | #6 · 710700 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 7. r11-low-revision-mismatch

Snapshot Revision 不一致，检查精确保留 M0。

合成 Rating：3.6187；六维参考：rating。

精确评价关联键：`f592b0b1342432d1d80803345fcefdbfedc21b436fa99b369184042d79faf706`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 721000 | 731000 | #4 · 731000 · 原结果 | #4 · 731000 · M0回退 | #4 · 731000 · M0回退 | #4 · 731000 · M0回退 |
| Synthetic 1 / 4 | 700700 | 730700 | #5 · 730700 · 原结果 | #5 · 730700 · M0回退 | #5 · 730700 · M0回退 | #5 · 730700 · M0回退 |
| Synthetic 31 / 4 | 721700 | 731700 | #6 · 731700 · 原结果 | #6 · 731700 · M0回退 | #6 · 731700 · M0回退 | #6 · 731700 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 8. r11-low-stale-prediction

个人估计证据过期，检查不能靠降低目标恢复推荐资格。

合成 Rating：3.6187；六维参考：stamina。

精确评价关联键：`0967155188601cbc7cf1573fd92a58a7393bad0d217cd80bc264b7a88bc1afbe`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 47 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 32 / 4 | 722400 | 732400 | #4 · 732400 · 原结果 | #4 · 732400 · M0回退 | #4 · 732400 · M0回退 | #4 · 732400 · M0回退 |
| Synthetic 2 / 4 | 701400 | 731400 | #5 · 731400 · 原结果 | #5 · 731400 · M0回退 | #5 · 731400 · M0回退 | #5 · 731400 · M0回退 |
| Synthetic 1 / 4 | 700700 | 710700 | #6 · 710700 · 原结果 | #6 · 710700 · M0回退 | #6 · 710700 · M0回退 | #6 · 710700 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 9. r11-low-crown-attempt-evidence

对比有近期独立演奏判定与缺少演奏证据的 FC 候选，不用分数校准替代皇冠证据。

合成 Rating：3.6187；六维参考：speed。

精确评价关联键：`c784133c22783a058534303e812a97001e19ee17d948b3b1b6d717383c99f18a`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 47 / 4 | 未玩 | fc | #1 · fc · 原结果 | #1 · fc · Ready · A | #1 · fc · Ready · A | #1 · fc · Ready · A |
| Synthetic 43 / 4 | 未玩 | fc | #2 · fc · 原结果 | #2 · fc · M0回退 | #2 · fc · M0回退 | #2 · fc · M0回退 |
| Synthetic 48 / 4 | 未玩 | fc | #3 · fc · 原结果 | #3 · fc · Ready · A | #3 · fc · Ready · A | #3 · fc · Ready · A |
| Synthetic 32 / 4 | 722400 | fc | #4 · fc · 原结果 | #4 · fc · M0回退 | #4 · fc · M0回退 | #4 · fc · M0回退 |
| Synthetic 2 / 4 | 701400 | fc | #5 · fc · 原结果 | #5 · fc · Ready · A | #5 · fc · Ready · A | #5 · fc · Ready · A |
| Synthetic 1 / 4 | 700700 | fc | #6 · fc · 原结果 | #6 · fc · M0回退 | #6 · fc · M0回退 | #6 · fc · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 10. r11-low-specialty-no-evaluator

专项、Discovery、Challenge 缺少各自证据时不能用六维或 Cohort 代替。

合成 Rating：3.6187；六维参考：rating。

精确评价关联键：`db6850dcbe3168be4e12bd66d4c9c884723753a5dfbc74493cc002a98488a355`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | speed | #1 · speed · 原结果 | #1 · speed · M0回退 | #1 · speed · M0回退 | #1 · speed · M0回退 |
| Synthetic 46 / 4 | 未玩 | discovery | #2 · discovery · 原结果 | #2 · discovery · M0回退 | #2 · discovery · M0回退 | #2 · discovery · M0回退 |
| Synthetic 44 / 4 | 未玩 | challenge | #3 · challenge · 原结果 | #3 · challenge · M0回退 | #3 · challenge · M0回退 | #3 · challenge · M0回退 |
| Synthetic 30(里谱) / 5 | 721000 | speed | #4 · speed · 原结果 | #4 · speed · M0回退 | #4 · speed · M0回退 | #4 · speed · M0回退 |
| Synthetic 1 / 4 | 700700 | discovery | #5 · discovery · 原结果 | #5 · discovery · M0回退 | #5 · discovery · M0回退 | #5 · discovery · M0回退 |
| Synthetic 31 / 4 | 721700 | challenge | #6 · challenge · 原结果 | #6 · challenge · M0回退 | #6 · challenge · M0回退 | #6 · challenge · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 11. r11-mid-supported-score

比较原目标、Daily/Progress/Stretch 的明确性及准备程度；估计值是合成输入。

合成 Rating：7.5350；六维参考：rating。

精确评价关联键：`87cf4fc9ebbd166c504b917dd193cffbd86307b9d7928f8b486a0654bc74e22b`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 821000 | 831000 | #4 · 831000 · 原结果 | #5 · 831000 · Ready · A | #4 · 831000 · Ready · A | #5 · 831000 · Ready · A |
| Synthetic 1 / 4 | 800700 | 830700 | #5 · 830700 · 原结果 | #6 · 830700 · Stretch | #5 · 825700 · Ready · A | #4 · 825700 · Ready · A |
| Synthetic 32 / 4 | 822400 | 832400 | #6 · 832400 · 原结果 | #4 · 832400 · Ready · A | #6 · 832400 · Ready · A | #6 · 832400 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 12. r11-mid-high-target

原目标高于个人合成 PB 估计，检查降低后的具体动作及其证据是否合理。

合成 Rating：7.5350；六维参考：stamina。

精确评价关联键：`88f7b4f35b121afcf00bf4c234457b04055cfdb6357a2c4b895ab604f4f6ed3c`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 47 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 823100 | 893100 | #4 · 893100 · 原结果 | #4 · 893100 · M0回退 | #4 · 838100 · Ready · A | #5 · 838100 · Ready · A |
| Synthetic 3 / 4 | 802100 | 872100 | #5 · 872100 · 原结果 | #5 · 872100 · M0回退 | #5 · 827100 · Ready · A | #6 · 827100 · Ready · A |
| Synthetic 8 / 4 | 805600 | 875600 | #6 · 875600 · 原结果 | #6 · 875600 · M0回退 | #6 · 820600 · Ready · A | #4 · 820600 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 13. r11-mid-low-target

原目标仅高于 PB 100 分且玩家 PB 超过 Cohort Q75；检查是否仍然过低。

合成 Rating：7.5350；六维参考：speed。

精确评价关联键：`803aa31f0a6d74eac4e74b6550e09b26f5e78530f6b82ed9a1c13960f804ceeb`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 823100 | 823200 | #4 · 823200 · 原结果 | #5 · 823200 · Ready · A | #4 · 823200 · Ready · A | #5 · 823200 · Ready · A |
| Synthetic 3 / 4 | 802100 | 802200 | #5 · 802200 · 原结果 | #6 · 802200 · Ready · A | #5 · 802200 · Ready · A | #6 · 802200 · Ready · A |
| Synthetic 8 / 4 | 805600 | 805700 | #6 · 805700 · 原结果 | #4 · 805700 · Ready · A | #6 · 805700 · Ready · A | #4 · 805700 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 14. r11-mid-lopsided-speed

检查速度需求偏科和未玩谱面的匹配解释；没有个人 HS 偏好证据。

合成 Rating：7.5350；六维参考：rating。

精确评价关联键：`a6acf5171c19ce56923cd946ef47133c053c9dc0d27b93707f41b14e8bceabce`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 821000 | 831000 | #4 · 831000 · 原结果 | #5 · 831000 · Ready · A | #4 · 831000 · Ready · A | #5 · 831000 · Ready · A |
| Synthetic 1 / 4 | 800700 | 830700 | #5 · 830700 · 原结果 | #6 · 830700 · Stretch | #5 · 825700 · Ready · A | #4 · 825700 · Ready · A |
| Synthetic 32 / 4 | 822400 | 832400 | #6 · 832400 · 原结果 | #4 · 832400 · Ready · A | #6 · 832400 · Ready · A | #6 · 832400 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 15. r11-mid-family-diversity

检查同家族谱面是否挤占优先尝试列表，以及质量与多样性的平衡。

合成 Rating：7.5350；六维参考：stamina。

精确评价关联键：`78516db3b134e14960ee14a92b751b672e07e59bd1ce026a10aa3540b8c1fabc`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 47 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 823100 | 833100 | #4 · 833100 · 原结果 | #5 · 833100 · Ready · A | #4 · 833100 · Ready · A | #5 · 833100 · Ready · A |
| Synthetic 3 / 4 | 802100 | 832100 | #5 · 832100 · 原结果 | #6 · 832100 · Stretch | #5 · 827100 · Ready · A | #6 · 827100 · Ready · A |
| Synthetic 8 / 4 | 805600 | 815600 | #6 · 815600 · 原结果 | #4 · 815600 · Ready · A | #6 · 815600 · Ready · A | #4 · 815600 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 16. r11-mid-small-cohort

有效样本量不足，检查精确保留 M0，不展示假可靠群体证据。

合成 Rating：7.5350；六维参考：speed。

精确评价关联键：`7a401b594cc5756e23c40a5396154b88d37f6d58bdbafe04694b4a0ba1387a06`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 823100 | 833100 | #4 · 833100 · 原结果 | #4 · 833100 · M0回退 | #4 · 833100 · M0回退 | #4 · 833100 · M0回退 |
| Synthetic 3 / 4 | 802100 | 832100 | #5 · 832100 · 原结果 | #5 · 832100 · M0回退 | #5 · 832100 · M0回退 | #5 · 832100 · M0回退 |
| Synthetic 8 / 4 | 805600 | 815600 | #6 · 815600 · 原结果 | #6 · 815600 · M0回退 | #6 · 815600 · M0回退 | #6 · 815600 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 17. r11-mid-revision-mismatch

Snapshot Revision 不一致，检查精确保留 M0。

合成 Rating：7.5350；六维参考：rating。

精确评价关联键：`44ade65b7902e6553f7cb246dfd97bd9611d1a069ff389ad8dfc4b0fe08f8850`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 46 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 821000 | 831000 | #4 · 831000 · 原结果 | #4 · 831000 · M0回退 | #4 · 831000 · M0回退 | #4 · 831000 · M0回退 |
| Synthetic 1 / 4 | 800700 | 830700 | #5 · 830700 · 原结果 | #5 · 830700 · M0回退 | #5 · 830700 · M0回退 | #5 · 830700 · M0回退 |
| Synthetic 32 / 4 | 822400 | 832400 | #6 · 832400 · 原结果 | #6 · 832400 · M0回退 | #6 · 832400 · M0回退 | #6 · 832400 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 18. r11-mid-stale-prediction

个人估计证据过期，检查不能靠降低目标恢复推荐资格。

合成 Rating：7.5350；六维参考：stamina。

精确评价关联键：`d8efe034461305d664a74f2e7896c1741a4b586a74eb52b9359c8727451a9cfb`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 47 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 823100 | 833100 | #4 · 833100 · 原结果 | #4 · 833100 · M0回退 | #4 · 833100 · M0回退 | #4 · 833100 · M0回退 |
| Synthetic 3 / 4 | 802100 | 832100 | #5 · 832100 · 原结果 | #5 · 832100 · M0回退 | #5 · 832100 · M0回退 | #5 · 832100 · M0回退 |
| Synthetic 8 / 4 | 805600 | 815600 | #6 · 815600 · 原结果 | #6 · 815600 · M0回退 | #6 · 815600 · M0回退 | #6 · 815600 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 19. r11-mid-crown-attempt-evidence

对比有近期独立演奏判定与缺少演奏证据的 FC 候选，不用分数校准替代皇冠证据。

合成 Rating：7.5350；六维参考：speed。

精确评价关联键：`7a3546cad1040190262bba96e21304a946280075073802e773af7df5ec69697d`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | fc | #1 · fc · 原结果 | #1 · fc · Ready · A | #1 · fc · Ready · A | #1 · fc · Ready · A |
| Synthetic 48 / 4 | 未玩 | fc | #2 · fc · 原结果 | #2 · fc · M0回退 | #2 · fc · M0回退 | #2 · fc · M0回退 |
| Synthetic 44 / 4 | 未玩 | fc | #3 · fc · 原结果 | #3 · fc · Ready · A | #3 · fc · Ready · A | #3 · fc · Ready · A |
| Synthetic 33 / 4 | 823100 | fc | #4 · fc · 原结果 | #4 · fc · M0回退 | #4 · fc · M0回退 | #4 · fc · M0回退 |
| Synthetic 3 / 4 | 802100 | fc | #5 · fc · 原结果 | #5 · fc · Ready · A | #5 · fc · Ready · A | #5 · fc · Ready · A |
| Synthetic 8 / 4 | 805600 | fc | #6 · fc · 原结果 | #6 · fc · M0回退 | #6 · fc · M0回退 | #6 · fc · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 20. r11-mid-specialty-no-evaluator

专项、Discovery、Challenge 缺少各自证据时不能用六维或 Cohort 代替。

合成 Rating：7.5350；六维参考：rating。

精确评价关联键：`92adfa501b9499920381021c77ab0ba6663f210ac1a0f13b715261f0d4af8bd2`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 45(里谱) / 5 | 未玩 | speed | #1 · speed · 原结果 | #1 · speed · M0回退 | #1 · speed · M0回退 | #1 · speed · M0回退 |
| Synthetic 46 / 4 | 未玩 | discovery | #2 · discovery · 原结果 | #2 · discovery · M0回退 | #2 · discovery · M0回退 | #2 · discovery · M0回退 |
| Synthetic 44 / 4 | 未玩 | challenge | #3 · challenge · 原结果 | #3 · challenge · M0回退 | #3 · challenge · M0回退 | #3 · challenge · M0回退 |
| Synthetic 30(里谱) / 5 | 821000 | speed | #4 · speed · 原结果 | #4 · speed · M0回退 | #4 · speed · M0回退 | #4 · speed · M0回退 |
| Synthetic 1 / 4 | 800700 | discovery | #5 · discovery · 原结果 | #5 · discovery · M0回退 | #5 · discovery · M0回退 | #5 · discovery · M0回退 |
| Synthetic 32 / 4 | 822400 | challenge | #6 · challenge · 原结果 | #6 · challenge · M0回退 | #6 · challenge · M0回退 | #6 · challenge · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 21. r11-high-supported-score

比较原目标、Daily/Progress/Stretch 的明确性及准备程度；估计值是合成输入。

合成 Rating：9.8780；六维参考：rating。

精确评价关联键：`43bc3924da2c7e9af5b6031c6c23af8121178281e0f255f34019103a7cafa01e`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 46 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 921000 | 931000 | #4 · 931000 · 原结果 | #4 · 931000 · Ready · A | #4 · 931000 · Ready · A | #5 · 931000 · Ready · A |
| Synthetic 1 / 4 | 900700 | 930700 | #5 · 930700 · 原结果 | #6 · 930700 · Stretch | #5 · 925700 · Ready · A | #4 · 925700 · Ready · A |
| Synthetic 32 / 4 | 922400 | 932400 | #6 · 932400 · 原结果 | #5 · 932400 · Ready · A | #6 · 932400 · Ready · A | #6 · 932400 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 22. r11-high-high-target

原目标高于个人合成 PB 估计，检查降低后的具体动作及其证据是否合理。

合成 Rating：9.8780；六维参考：stamina。

精确评价关联键：`78776d59977b1cc372fc57d14549e2996d95a87b0d5e093251cca98790b0ea96`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 47 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 923100 | 993100 | #4 · 993100 · 原结果 | #4 · 993100 · M0回退 | #4 · 938100 · Ready · A | #4 · 938100 · Ready · A |
| Synthetic 3 / 4 | 902100 | 972100 | #5 · 972100 · 原结果 | #5 · 972100 · M0回退 | #5 · 927100 · Ready · A | #5 · 927100 · Ready · A |
| Synthetic 32 / 4 | 922400 | 992400 | #6 · 992400 · 原结果 | #6 · 992400 · M0回退 | #6 · 937400 · Ready · A | #6 · 937400 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 23. r11-high-low-target

原目标仅高于 PB 100 分且玩家 PB 超过 Cohort Q75；检查是否仍然过低。

合成 Rating：9.8780；六维参考：speed。

精确评价关联键：`a2a25c1b906f2adeeeb11326d56713b88d41b87ade16a8ffcbe4d117fd920641`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 923100 | 923200 | #4 · 923200 · 原结果 | #5 · 923200 · Ready · A | #4 · 923200 · Ready · A | #5 · 923200 · Ready · A |
| Synthetic 3 / 4 | 902100 | 902200 | #5 · 902200 · 原结果 | #6 · 902200 · Ready · A | #5 · 902200 · Ready · A | #6 · 902200 · Ready · A |
| Synthetic 8 / 4 | 905600 | 905700 | #6 · 905700 · 原结果 | #4 · 905700 · Ready · A | #6 · 905700 · Ready · A | #4 · 905700 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 24. r11-high-lopsided-speed

检查速度需求偏科和未玩谱面的匹配解释；没有个人 HS 偏好证据。

合成 Rating：9.8780；六维参考：rating。

精确评价关联键：`29808ca9fa063b21118d63fa51b8900fe9742ba710f8c6e1cf807a3bf4426d86`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 46 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 921000 | 931000 | #4 · 931000 · 原结果 | #4 · 931000 · Ready · A | #4 · 931000 · Ready · A | #5 · 931000 · Ready · A |
| Synthetic 1 / 4 | 900700 | 930700 | #5 · 930700 · 原结果 | #6 · 930700 · Stretch | #5 · 925700 · Ready · A | #4 · 925700 · Ready · A |
| Synthetic 32 / 4 | 922400 | 932400 | #6 · 932400 · 原结果 | #5 · 932400 · Ready · A | #6 · 932400 · Ready · A | #6 · 932400 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 25. r11-high-family-diversity

检查同家族谱面是否挤占优先尝试列表，以及质量与多样性的平衡。

合成 Rating：9.8780；六维参考：stamina。

精确评价关联键：`c1f240c2b184010b3a4bd2dea60a33d5288ff42885d8ee123f9bd35e9d0cd928`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 47 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 923100 | 933100 | #4 · 933100 · 原结果 | #4 · 933100 · Ready · A | #4 · 933100 · Ready · A | #4 · 933100 · Ready · A |
| Synthetic 3 / 4 | 902100 | 932100 | #5 · 932100 · 原结果 | #6 · 932100 · Stretch | #5 · 927100 · Ready · A | #5 · 927100 · Ready · A |
| Synthetic 32 / 4 | 922400 | 932400 | #6 · 932400 · 原结果 | #5 · 932400 · Ready · A | #6 · 932400 · Ready · A | #6 · 932400 · Ready · A |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 26. r11-high-small-cohort

有效样本量不足，检查精确保留 M0，不展示假可靠群体证据。

合成 Rating：9.8780；六维参考：speed。

精确评价关联键：`d36c6a458f8ec6195eccd887869db75ed124c72d3ee9585c1091414d8a6d2bb6`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 44 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 923100 | 933100 | #4 · 933100 · 原结果 | #4 · 933100 · M0回退 | #4 · 933100 · M0回退 | #4 · 933100 · M0回退 |
| Synthetic 3 / 4 | 902100 | 932100 | #5 · 932100 · 原结果 | #5 · 932100 · M0回退 | #5 · 932100 · M0回退 | #5 · 932100 · M0回退 |
| Synthetic 8 / 4 | 905600 | 915600 | #6 · 915600 · 原结果 | #6 · 915600 · M0回退 | #6 · 915600 · M0回退 | #6 · 915600 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 27. r11-high-revision-mismatch

Snapshot Revision 不一致，检查精确保留 M0。

合成 Rating：9.8780；六维参考：rating。

精确评价关联键：`f5ce0f6c5e1541d29a2507ca927e5bf1df64932c74b36566e6e7706bc0fd5de8`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 46 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 43 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 45(里谱) / 5 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 30(里谱) / 5 | 921000 | 931000 | #4 · 931000 · 原结果 | #4 · 931000 · M0回退 | #4 · 931000 · M0回退 | #4 · 931000 · M0回退 |
| Synthetic 1 / 4 | 900700 | 930700 | #5 · 930700 · 原结果 | #5 · 930700 · M0回退 | #5 · 930700 · M0回退 | #5 · 930700 · M0回退 |
| Synthetic 32 / 4 | 922400 | 932400 | #6 · 932400 · 原结果 | #6 · 932400 · M0回退 | #6 · 932400 · M0回退 | #6 · 932400 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 28. r11-high-stale-prediction

个人估计证据过期，检查不能靠降低目标恢复推荐资格。

合成 Rating：9.8780；六维参考：stamina。

精确评价关联键：`2092bbd7c3152d06522ebbf078a058030fb011ea3b818325de27a30aa4bb3825`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | synthetic-score | #1 · synthetic-score · 原结果 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 | #1 · synthetic-score · M0回退 |
| Synthetic 48 / 4 | 未玩 | synthetic-score | #2 · synthetic-score · 原结果 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 | #2 · synthetic-score · M0回退 |
| Synthetic 47 / 4 | 未玩 | synthetic-score | #3 · synthetic-score · 原结果 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 | #3 · synthetic-score · M0回退 |
| Synthetic 33 / 4 | 923100 | 933100 | #4 · 933100 · 原结果 | #4 · 933100 · M0回退 | #4 · 933100 · M0回退 | #4 · 933100 · M0回退 |
| Synthetic 3 / 4 | 902100 | 932100 | #5 · 932100 · 原结果 | #5 · 932100 · M0回退 | #5 · 932100 · M0回退 | #5 · 932100 · M0回退 |
| Synthetic 32 / 4 | 922400 | 932400 | #6 · 932400 · 原结果 | #6 · 932400 · M0回退 | #6 · 932400 · M0回退 | #6 · 932400 · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 29. r11-high-crown-attempt-evidence

对比有近期独立演奏判定与缺少演奏证据的 FC 候选，不用分数校准替代皇冠证据。

合成 Rating：9.8780；六维参考：speed。

精确评价关联键：`5bc3ba02c844a721e56288effad09e595358da878e819e68cad3006e4d2452e2`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 43 / 4 | 未玩 | fc | #1 · fc · 原结果 | #1 · fc · Ready · A | #1 · fc · Ready · A | #1 · fc · Ready · A |
| Synthetic 48 / 4 | 未玩 | fc | #2 · fc · 原结果 | #2 · fc · M0回退 | #2 · fc · M0回退 | #2 · fc · M0回退 |
| Synthetic 44 / 4 | 未玩 | fc | #3 · fc · 原结果 | #3 · fc · Ready · A | #3 · fc · Ready · A | #3 · fc · Ready · A |
| Synthetic 33 / 4 | 923100 | fc | #4 · fc · 原结果 | #4 · fc · M0回退 | #4 · fc · M0回退 | #4 · fc · M0回退 |
| Synthetic 3 / 4 | 902100 | fc | #5 · fc · 原结果 | #5 · fc · Ready · A | #5 · fc · Ready · A | #5 · fc · Ready · A |
| Synthetic 8 / 4 | 905600 | fc | #6 · fc · 原结果 | #6 · fc · M0回退 | #6 · fc · M0回退 | #6 · fc · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____

## 30. r11-high-specialty-no-evaluator

专项、Discovery、Challenge 缺少各自证据时不能用六维或 Cohort 代替。

合成 Rating：9.8780；六维参考：rating。

精确评价关联键：`245ac4137380bf9df206e9228a6fb9d8683a1575324dbb3036dfb0f18da2124a`

| 歌曲 / 难度 | 当前 PB | 原目标 | M0 | M1 | M2 | M3 |
|---|---:|---:|---|---|---|---|
| Synthetic 46 / 4 | 未玩 | speed | #1 · speed · 原结果 | #1 · speed · M0回退 | #1 · speed · M0回退 | #1 · speed · M0回退 |
| Synthetic 43 / 4 | 未玩 | discovery | #2 · discovery · 原结果 | #2 · discovery · M0回退 | #2 · discovery · M0回退 | #2 · discovery · M0回退 |
| Synthetic 45(里谱) / 5 | 未玩 | challenge | #3 · challenge · 原结果 | #3 · challenge · M0回退 | #3 · challenge · M0回退 | #3 · challenge · M0回退 |
| Synthetic 30(里谱) / 5 | 921000 | speed | #4 · speed · 原结果 | #4 · speed · M0回退 | #4 · speed · M0回退 | #4 · speed · M0回退 |
| Synthetic 1 / 4 | 900700 | discovery | #5 · discovery · 原结果 | #5 · discovery · M0回退 | #5 · discovery · M0回退 | #5 · discovery · M0回退 |
| Synthetic 32 / 4 | 922400 | challenge | #6 · challenge · 原结果 | #6 · challenge · M0回退 | #6 · challenge · M0回退 | #6 · challenge · M0回退 |

评价状态：**pending**

整体偏好（M0/M1/M2/M3/都不合理）：____

问题（目标过高/过低、理由不清、重复、类型不合适、其他）及建议：____
