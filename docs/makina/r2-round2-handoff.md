# MY MAKINA 第二轮开发交接

> 历史交接材料，仅用于复现当轮结果。当前候选的自选练习、生效日和回退要求请看[第三轮规则](r2-round3-contract.md)与[发布手册](r2-round3-runbook.md)。数据库升级后直接退回原主线有误发奖励和重复扣款风险。

[Owner 验收单](../../reports/makina/r2-round2-owner-review.md) · [总报告](../../reports/makina/r2-round2.md) · [命令速查](r2-commands.md) · [长期策划](long-term-design.md) · [公共契约](r2-round2-contract.md)

**交接范围**　分支 `candidate/makina-r2-round1`，从第一轮交接提交 `a45b74c1f4ebf4a3879697ee1aec7d39438849f4` 继续。R2.0 至 R2.5 均已实现为可运行的候选。未合并、未部署、未写生产。

## 直接体验

环境准备与[第一轮交接](r2-handoff.md#在空白-linux-环境复现)相同：CPython 3.11、独立临时目录、思源黑体。随后在仓库根目录运行：

```sh
# 指定合成账号，先自动练若干周，再逐条输入命令
python -I -B tests/makina/experience_r2b.py --play 综合练习:13

# 生成五个账号的可点击离线页面，写到 $QA_EVIDENCE_DIR/review
python -I -B tests/makina/experience_r2b.py --review
```

交互时输入与 QQ 中相同的命令。`@推荐` 送来一批新目标，`@练习` 打一轮并同步，`@明天`、`@下周` 推进时间，`@退出` 结束。账号有新玩家、老玩家、综合练习、回归、低频等，时间和成绩全部为合成，走真实的结算、授权复核、渲染和回执代码。

仓库内已带一份离线页面 [r2-round2-review](../../reports/makina/r2-round2-review/index.html)，下载后用浏览器打开，点图下按钮即可翻页。

## 从哪里改

| 内容 | 文件 |
|---|---|
| 接入方式与钩子 | [features.py](../../taiko_bot/makina/features.py)，约束见[公共契约](r2-round2-contract.md) |
| 主页、下一步与庆祝 | `companion.py`、`companion_projection.py`、`goal_suggestions.py` |
| 羁绊规则与阶段 | `bond_catalog.py`、`weekly_budget.py`、`relationship.py` |
| 回忆、分享 | `keepsakes.py`、`memories.py`、`sharing.py` |
| 回信、月报、清单 | `correspondence.py`、`checklist.py` |
| 衣橱、商店、主题 | `wardrobe.py`、`wardrobe_catalog.py`、`collection.py` |
| 季度、周年、对照、习惯 | `chapters.py`、`chapter_evidence.py`、`habits.py` |
| 文案 | `voice.py`、`voice_book/`、`story_book.py` |
| 发送、回执与统计 | `service.py`、`visits.py`、`runtime/player/makina.py` |

## 一起改的日期

三处共用同一个起始周一 **2027-01-04**（上海时间零点）。它必须晚于部署，部署若推迟，请一起改到之后的周一：

1. `bond_catalog.TABLES` 的 `starts`（羁绊规则）。
2. `wardrobe_catalog.py` 中五个主题的起始日，每 12 周一个。
3. `chapters.SEASON_ANCHOR`（季度章节）。

## 数据库

`growth_007.sql` 新建五张表，`growth_008.sql` 新建一张，不修改任何已有表。

| 表 | 存什么 | 丢失后 |
|---|---|---|
| `makina_setting` | 称呼、收藏目标、主题与习惯开关、读取进度 | 玩家选择丢失，进度可重建 |
| `equipped_item` | 正在使用的配色、背景、边框、表情、服装 | 玩家需重新搭配 |
| `personal_memory` | 个人回忆卡、编号、收藏标记 | 内容可由事实重建，编号与收藏丢失 |
| `practice_checklist` | 下次出勤清单 | 玩家需重新选歌 |
| `makina_review` | 每周、每月、每季、每年回顾 | 可由事实重建 |
| `makina_send_intent` | 正在发送的庆祝 | 最多重复庆祝一次 |

- **顺序**　先执行迁移，再上代码。迁移只新增表，运行中的旧代码不受影响。
- **回滚代码**　保留新表即可。旧代码不读新表，物品和账本照常使用。演练程序是 [rollback_r2b.py](../../tests/makina/rollback_r2b.py)，结果见[总报告](../../reports/makina/r2-round2.md#database)。不要用旧代码重新执行安装程序，它会拒绝版本更高的数据库。
- **恢复新代码**　旧代码结清的新规则周会在首次结算时补差一次羁绊。

## 验证命令

```sh
python -I -B tests/makina/run_qa.py                      # 全部 Makina 用例，约六至八分钟
python -I -B tests/makina/run_qa.py --patterns=test_r2b_journey.py   # 完整流程与逐个按钮
python -m pytest tests/da2/test_makina_r2b_*.py tests/da2/test_makina_r2_*.py tests/da2/test_growth_postgres.py tests/da2/test_growth_acceptance.py
python -I -B tests/makina/lifecycle_r2b.py --players 综合练习 --weeks 52     # 一名玩家的一年
```

PostgreSQL 用例需一次性隔离环境，准备方式同仓库其他 `tests/da2`，不要指向业务库。
