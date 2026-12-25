# Viewer 组合推荐与 Bot 送达回执

从 Bot 0.49.1 和 Viewer 1.29.5 起，网页保留刷分、徽章、专项与探索、皇冠四个分类。每类显示的曲目和顺序取自 Bot 最近确认送达的推荐，通过上架状态、成绩来源和撤销检查后展示。成绩偏好可以显示 6、6、2、2，均衡仍为 4、4、4、4。候选不足时保留实际数量。

读取回执时按送达的动作计算数量。同批次换一批但未成功送达时，后续选曲预算不会裁切已送达的曲目。未保存送达回执的旧批次沿用 Bot 的展示规则。列表和详情共用同一可见范围。接口继续检查四个分类、动作唯一性、模块归属及字段白名单。

发布时先更新 Viewer，再更新 Bot。旧版 Viewer 会拒绝单个分类超过四项的响应。

## 历史记录

### 0.44.2 的四首上限

核对 Viewer 的 `recommendation-portfolio-snapshot-v1.schema.json` 与 `decodeSnapshot`
发现：四个分区 `pb/flag/specialist/crown` 都是必填项，每区 `maxItems: 4`；允许少于
四条。解码器还检查全部 actionId 唯一，禁止额外字段或分区、字段类型错误及卡片模块混放。

0.44.0／0.44.1 候选误把 Bot 的偏好展示预算用于 Viewer；探索、专项、皇冠或成绩方向
可能向一个分区输出六首，违反原契约。0.44.2 修正 `project_viewer`，始终按原顺序截取
每区最多四个原目标，不使用 Bot 的 `displayLimits`。目标、顺序、动作标识及批次不重算，
Bot 的偏好展示、送达记录和练习进度不变。Viewer 仓库、Schema、接口路径均未修改。

候选充足时实际输出为：

| 保存的方向 | 刷分 | 徽章 | 专项与探索 | 皇冠 | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 均衡 | 4 | 4 | 4 | 4 | 16 |
| 探索／专项 | 4 | 3 | 4 | 3 | 14 |
| 成绩 | 4 | 4 | 2 | 2 | 12 |
| 皇冠 | 4 | 3 | 3 | 4 | 14 |

这是每区最多四首的上限契约，不是各方向均保证补满 16 首。空分区仍显式保留，数据不足
不补造目标；隐藏的第五、六首仍不能通过 Viewer 的当前可见动作校验读取详情。

### 验证

- `qa-8e44404794fe`：Viewer 投影、15 种偏好组合、超大 Bot 数量预算、空分区、偏好设置
  与 R3 运行态共 21 项通过，外部访问违规 0。
- `qa-eaa5be1ced2e`：冻结批次、投影、结算及 R3 展示容量共 40 项通过，外部访问违规 0。
- 使用上述用例导出的合成 DTO 调用 Viewer 原始 `decodeSnapshot`：15 组全部通过；
  另将一个分区增至六首，确认拒绝为 `INVALID_PROVIDER_RESPONSE`。
- Viewer 原有 `portfolioProvider.test.ts` 与 `portfolioService.test.mjs`：21 项全部通过，
  包含完整 16 首身份、目标、顺序、详情可见性以及授权／批次变化拒绝。

复核导出 DTO 的命令（解码器直接从 Viewer 仓库加载）：

```sh
node --experimental-transform-types scripts/makina/verify_viewer_contract.mjs \
  /home/sigaer/taiko/taiko-forum/taiko_viewer/server/services/recommendation-portfolio/contract.ts \
  /var/tmp/taiko-makina-qa-vault/runs/qa-8e44404794fe/evidence/viewer-preferences-contract.json
```

所有验证输入均为合成数据，没有读写真实成绩、推荐批次或业务配置。
0.44.2 已于北京时间 2026-12-11 16:24 上线，见 [上线验收](releases/0.44.2-makina-preferences-specialist-viewer.md)。

### 安装包

- `qa-0e1f9ad3668d`：离线安装 `/opt/taiko-bot/releases/0.44.2`，`pip check` 通过。
- Wheel：`/var/tmp/taiko-viewer-contract/wheelhouse/taiko_bot-0.44.2-py3-none-any.whl`，
  SHA-256 为 `2654356551e58e50619ba2b941a1138a48266a6a1f1cd5794b3f5cd0f0bc9d6d`。
- `qa-e4b76e716a8a`：候选解释器加载的 103 个业务模块全部来自安装包；投影文件与工作区
  逐字节一致，三项契约测试通过。再次把安装包输出的 15 组合 DTO 交给真实 Viewer 解码器，
  全部通过，六条反例仍被拒绝。
