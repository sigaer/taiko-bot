# 推荐资料随曲库更新

0.35.2 修复普通“推荐歌曲”首次计算时因固定离线索引过期而失败的问题。

2026-12-03 的生产核查：只有 `catalogRevision` 不一致，算法指纹与官方完整性检查均通过。变化发生在 `song_data.json`、`song_data_raw.json`；包括 `isPlayed` 等字段。当前国服 4,784 张谱面全部可按谱面文件哈希、难度、星级和音符数复用结构分析。不是用户白名单问题。

## 运行行为

- `portfolio.catalog_material` 从原有 `inputs/catalog.json` 读取已审核资料。原索引、节奏资料与玩家描述文件保持不变。
- 计算前验证曲库版本、分析算法、官方来源和完整性。需要更新时，在原推荐状态目录生成唯一的 `catalog-material.jsonl.gz` 派生缓存。
- 未变谱面复用分析；新增或变更谱面重新分析。节奏证据只沿用源文件哈希和谱面语义均未变的条目；算法变化时撤回旧节奏证据。
- 缓存刷新受文件锁保护，临时文件通过完整读取及版本复核后才原子替换；中途失败保留上一份完整缓存。原有不支持分析的谱面仍遵循逐谱排除规则，不伪造证据。
- 曲库刷新后，下次需要生成推荐的请求会自动维护这些派生资料。已冻结推荐批次、交付记录和玩家成绩不因资料刷新而重建。
- 校验日志分别报告 `catalog_revision_mismatch`、`algorithm_revision_mismatch`、`official_catalog_incomplete`，不再把所有失败归为模糊的索引过期。

## 发布预检

`scripts/deploy_taiko.sh` 在切换解释器前，读取正在运行的 Bot 的推荐配置，使用候选解释器检查推荐资料。如果资料缺失或过期，部署提前终止。

必要时先通过现有 memory QA 包装运行候选解释器：

```bash
/opt/taiko-bot/releases/VERSION/bin/python -I -B \
  -m taiko_bot.portfolio.catalog_material \
  --service-pid "$(systemctl show taiko-bot.service -p MainPID --value)" --prepare
```

只更新派生推荐缓存，不重新抓取曲库、不读取玩家成绩、不修改配置或 Publication。

## 定向验证

在 memory QA 包装内运行：

```bash
/opt/taiko-bot/current/bin/python -I -B scripts/recommendation_pilot/test_catalog_material.py
```

覆盖曲目元数据变化、新增与下架、星级与源文件变化、算法升级、不完整官方目录、损坏缓存、刷新期间曲库变化，以及原有推荐批次、权限、换批和出图契约。所有玩家与图片输入均为合成数据。

`scripts/recommendation_pilot/check_catalog_runtime.py` 用候选安装包、当前公共曲库、40 条合成成绩和临时推荐库，检查真实 worker 冷计算、图片生成和缓存复用；不读取或复制真实玩家成绩。
