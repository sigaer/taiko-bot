# MY MAKINA R2 第二轮 · 公共契约

> 历史交接材料，仅用于复现当轮结果。当前候选的自选练习、生效日和回退要求请看[第三轮规则](r2-round3-contract.md)与[发布手册](r2-round3-runbook.md)。数据库升级后直接退回原主线有误发奖励和重复扣款风险。

开发期约定，供并行工作包使用。产品口径以[长期策划](long-term-design.md)为准，进度见[第二轮进度](../../reports/makina/r2-round2-progress.md)。

## 接入点

每条产品线是 `taiko_bot/makina/` 下的一个模块，钩子见 [features.py](../../taiko_bot/makina/features.py)。引擎仍只有一个：先结算，再执行玩家动作，最后在同一只读快照中装配页面。图片与文字使用 `presentation/` 的画布、部件和 `check_visible`。

| 钩子 | 时机 | 约束 |
|---|---|---|
| `settle` | 结算事务内、奖励之后 | 只写可重建的投影和一次性权益，重复执行结果不变 |
| `act` | 写事务内 | 动词以 `r2.` 开头。返回结果代码，不返回文案。可重放 |
| `attach` | 只读快照 | 查询有界，不全量回放历史 |
| `hints` | 主页 | 首页最多展示两条，写清下一步命令 |
| `project`／`render`／`LAYOUTS` | 呈现 | 只接收冻结的展示 DTO，不接触账号标识或原始成绩 |

## 数据

- 规则 JSON 在 PostgreSQL 中是不可变快照。新增数值写成带生效周的 Python 表，已发布的表不再修改。
- 奖励只走 `ledger.credit`。物品只走 `inventory_entitlement`，来源为 `purchase/…`、`achievement/…`、`level/N`、`bond/N` 或 `event/…`。
- 新表见 [r2_schema.py](../../taiko_bot/makina/r2_schema.py) 与 [growth_007.sql](../../da2/sql/growth_007.sql)，两边保持一致。SQL 仅使用两种数据库均支持的写法，`ON CONFLICT(player,…)` 由适配层补上运行编号。
- `makina_setting` 的键：`nickname`、`collection_goal`、`share`、`theme.*`、`bond.adjusted`、`habits`、`memories.progress`。`equipped_item.slot`：`palette`、`background`、`frame`、`expression`、`outfit`。称号仍用 `equipped_title`。
- 个人回忆的 `memory_key` 由原目标或事件标识构成。补证更新同一行并递增 `revision`。`number` 是玩家看到的稳定编号。
- 周、月、季、年回顾共用 `makina_review`，每个周期一行，`basis` 是所依据事实的摘要，变化时更新 `payload` 与 `revision`。

## 命令

| 模块 | 命令（均以 `makina ` 开头） |
|---|---|
| relationship | `羁绊`、`故事`、`故事 N`、`称呼`、`称呼 名字`、`称呼 默认`、`成长礼物` |
| keepsakes | `个人回忆 [筛选] [页]`、`回忆卡 N`、`收藏回忆 N`、`取消收藏 N`、`分享 回忆 N`、`确认分享`、`取消分享` |
| correspondence | `回信 [N]`、`月报 [N]`、`清单`、`加入清单 …`、`移出清单 N`、`清单上移 N`、`清空清单`、`确认清空清单`、`延续清单` |
| wardrobe | `衣橱`、`商店 分类`、`试穿 N`、`卸下 分类`、`收藏目标 [N]`、`取消收藏目标`、`主题 [N]`、`档案商店`。`商品/兑换/确认兑换/装备 N` 沿用，新物品编号从 201 起 |
| chapters | `季度 [N]`、`周年`、`成长对照`、`分享 季度 N`、`分享 周年` |

`分享` 由 keepsakes 统一实现。提供内容的模块实现 `share_card(conn, grant, kind, number, now)`，返回不含账号信息的展示 DTO。

## 所有权

| 工作包 | 独占文件 |
|---|---|
| 目标 | `goal_suggestions.py`、`goal_shortlist.py`、`tests/makina/test_r2b_goals.py` |
| 性能 | `engine.py`、`native*.py`、`continuous_views.py`、`shared_experience*.py`、`da2/growth.py`、`da2/runtime.py`、`portfolio/batch.py`、性能测试 |
| 可靠性 | `service.py`、`visits.py`、`runtime/player/makina.py`、`scripts/makina/visit_metrics*`、`growth_008.sql`、`tests/da2/test_growth_*` |
| 关系 | `relationship.py`、`bond_catalog.py`、`weekly_budget.py`、`views.py`、`presentation/relationship.py` |
| 回忆 | `keepsakes.py`、`memories.py`、`memory_projection.py`、`presentation/keepsakes.py` |
| 回信 | `correspondence.py`、`checklist.py`、`presentation/correspondence.py` |
| 装扮 | `wardrobe.py`、`wardrobe_catalog.py`、`collection.py`、`presentation/wardrobe.py`、`presentation/canvas.py` |
| 篇章 | `chapters.py`、`presentation/chapters.py` |
| 文案 | `voice.py`、`voice_book/`、`story_book.py` |
| 主代理 | `features.py`、`qq.py`、`copy.py`、`models.py`、`companion*.py`、主页版式、集成与文档 |

需要改他人文件时，在交付说明中写出补丁和理由，由主代理合入。
