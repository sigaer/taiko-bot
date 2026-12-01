# 国行全曲库专项回放

候选版从华立官方可玩清单枚举每个歌曲 ID 和难度。谱面索引可跨玩家复用。个人回放和 Owner 决定另存于私有目录。Bot 通过既有推荐组合入口读取与当前授权成绩版本和曲库匹配的结果。

## 建立与更新索引

在仓库的隔离 Python 环境运行。传入核验过的国行官方权限清单或带同一份官方清单的 R1.7.2 回放归档、对应公共曲库目录、本地 ESE 谱库和可选的本地内容寻址资源目录。

```sh
python -I scripts/recommendation_pilot/build_specialist_catalog.py \
  --authority "$official_report" --songs "$catalog" \
  --tja-root "$ese" --asset-root "$local_assets" --output "$index"
```

增量构建时加 `--reuse "$previous_index"`。完整枚举本次可玩清单后按源文件内容、难度、星数、音符数及解析算法版本复用。输出经临时文件原子替换。每行保存谱面身份、文件路径、源指纹及结构或排除原因。索引包含整谱、分段与尾段时序统计，短爆发、持续手速、体力、节奏、混色特征及音型指纹。对于可完整验证的分歧谱，分别保存 N/E/M 三条路线；尚未确定路线的训练动作暂缓。文件末尾带条数校验所需的内容摘要。

## 个人回放

```sh
python -I scripts/recommendation_pilot/evaluate_full_specialist.py \
  --center "$center" --catalog "$catalog" --index "$index" \
  --round2 "$round2" --round3 "$round3" --round4 "$round4" \
  --reviewed "$accepted_workbook" --receipt "$owner_receipt" \
  --identities "$chart_identities" --output "$private_new_directory"
```

回放校验原曲库、Publication、个人成绩指纹与已接受的工作簿。已玩谱使用原生 V2 需求和本谱判定。无本谱记录时，先用谱面特征和归一化需求找最多五个不同歌曲族的已玩近邻，再核对玩家在近邻上的实际表现。最少三张近邻，且至少三分之二提供支持。目标谱、同族谱及相同音符时序均不能为目标提供旁证。未玩动作显示「本谱暂无实绩」，以有限信心展示。已存在但不完整的个人记录不会转为未玩。

五个技术维度可在本谱缺少 V2 定数时检索已核验的时序和有定数的同类已玩谱，单列需求依据。精度沿用原生精度需求、整谱稳定性和其他维度门槛。相似谱上的判定只用于旁证。各训练维度分别排名。先选能直接覆盖弱项的不同谱面，再保留仍合格的已认可发展目标。回放同时记录取消保留优先时的六首，以便识别排序和保留策略各自的影响。

输出包括四模块组合、Bot 分页预览及逐谱候选对照。对照记录各维度的正式名次、精度单看整谱结构的排序、近邻来源、资格不足原因、同快照遮住本谱判定的回测结果。PB、FLAG、皇冠动作从已验收组合继承并逐模块验证。
