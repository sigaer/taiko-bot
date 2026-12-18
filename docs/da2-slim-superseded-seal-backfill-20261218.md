# 2026-12-18 · 六表迁移误排除来源的补迁

代码在 `main`（原分支 `fix/slim-superseded-seal-backfill`，基于 `migration/da2-postgresql` `59f8d34`）；Bot 0.48.6。

> **2026-12-18 17:42 之后**：补迁所依据的旧成绩表和旧 JSON 已按要求删除（见
> [da2-status.md](da2-status.md)）。本文的工具不能再对生产库运行，以下内容是执行记录。

## 结论

六表切换把一批**最活跃**的来源误写成了 `excluded`：迁移前在 PostgreSQL 上做过原生
Wahlap 更新的账号，切换后查不到任何当前成绩和历史。这不是数据歧义，也不是保守取舍，
而是迁移脚本复制了旧读者的 SQL，却没有复制让那条 SQL 成立的行级策略。旧表里的数据
完整，可以按旧读者的口径原样补回。

| | QA 快照 | 生产（12-18 15:45 补迁时） |
| --- | --- | --- |
| 受影响来源 | 198 | 202 |
| 其中仍无当前成绩（`restore`） | 198 | 194 |
| 其中已被重新拉取（`history_only`） | 0 | 8 |
| 与本问题无关的排除（只在旧 manifest run 出现） | 31 | 31 |

**生产已于 2026-12-18 补迁并验证**，见“生产执行结果”。本文记录根因、修复、QA 演练结果和
生产操作步骤。

## 根因

旧模型里，`current_only` 来源由 `score.current_seal` 指定当前文档。来源第一次原生更新时，
旧 `score.admit_wahlap`（`maintenance/da2/production/wahlap.sql`）做三件事：

1. 把封印的 digest 记进 `score.native_origin.baseline_digest`；
2. 把 `score.source.kind` 改成 `managed`，之后由 `score.head` 指定当前文档；
3. **不删除** `score.current_seal` 那一行。

“这条封印已被取代”靠同文件里的限制性策略表达：

```sql
CREATE POLICY active_seal ON score.current_seal AS RESTRICTIVE FOR SELECT TO da2_score_app
 USING(NOT EXISTS (SELECT FROM score.native_origin n WHERE ...
   AND n.baseline_digest=current_seal.digest));
```

策略只对 `da2_score_app` 生效。运行时用这个角色读 `ScoreRepository.CURRENT_DOCUMENTS`，
被取代的封印不可见，`seal.digest IS NULL` 成立，于是读到 head —— 规则一直是明确的
“head 生效”。

`da2/slim/migrate.py` 和四个 `validate*` 脚本复用了同一条 SQL，但跑在管理连接上
（`taiko_db_admin`，superuser + BYPASSRLS）。策略不生效，被取代的封印照样被 JOIN 出来：

- managed 分支要求 `seal.digest IS NULL` → 不满足；
- current_only 分支要求 `kind='current_only'` → 不满足。

两条都不满足的来源被写成 `excluded=true, current_present=false,
exclusion_reason='legacy-source-without-verified-current'`，其 head 历史和恢复历史也没有
迁入。验证脚本用同一条 SQL、同一类连接，所以新旧两边同样少了这批来源，报告
`1,843 / 1,843` 通过；迁移报告里 `history_baseline_suppressed=0` 也是同一原因 ——
该规则针对的恰好就是被排除的这一类。

`da2-slim-cutover.md` §1.2 把这 198 行描述为“带 `current_seal` 的 managed 行、旧读者不认”，
`taikoupdate-availability-fix-20261218.md` 把 2258735 描述为“歧义分支，迁移保守排除”。
两处都不准确：旧运行时一直在正常读这些来源。

0.48.5 的 `da2_slim.readmit_source` 只在下一次授权更新时清掉排除标记。它让用户能重新
更新，但不带回旧数据：更新前仍然查不到成绩；更新后历史只剩当次一条，游戏端当时没有
返回的谱面和被锁定谱面的旧值也不会回来。

## 修复

- `da2/slim/legacy.py`：把“被取代的封印不生效”直接写进 SQL（`ACTIVE_SEAL_JOIN`），
  不再依赖连接角色。`current_documents()` 在任何连接上都给出旧运行时的结果。没有改
  `da2/score_repo.py`：`score.native_origin` 只由生产维护 SQL 创建，改它会让只安装
  `da2/sql/score*.sql` 的测试库无法执行该查询。
- `da2/slim/migrate.py`：改用上述规则；逐来源处理和快照写入拆成模块级函数，供补迁复用。
  新库重新迁移不会再出现这个问题。
- `da2/slim/validate*.py`、`benchmark.py`：改用 `legacy.current_documents()`；`validate`
  报告新增 `superseded_seal`、`old_only_sources`、`new_only_sources`。
- `da2/slim/backfill.py`：一次性补迁工具，见下。
- `tests/da2/test_slim_backfill.py`、`tests/da2/slim_legacy_fixture.py`：合成旧库上的回归。

### 补迁规则

候选 = 修正规则下的旧有效当前来源中，六表里没有 `legacy-observation:{revision}:0` 快照的。
逐来源取与运行时 admission 相同的事务级 advisory lock，再按六表里的现状处理：

| 现状 | 处理 |
| --- | --- |
| 无当前成绩（仍 excluded，或只有身份行） | `restore`：写回 kind/region/extra、`chart_score`、全部旧观察与恢复历史快照，`last_snapshot_key` 指向旧 head 的当前快照；结果与用修正规则重新迁移逐项相同 |
| 切换后已被运行时写入新当前 | `history_only`：**不动** `chart_score`、`extra`、token，只补旧快照；锁定谱面旧值与新当前不同的写进报告，不改写 |
| 切换后已被用户删除（`deleted=true`） | 跳过并记入报告，不复活 |
| 因其他原因排除 | 跳过并记入报告 |

`--restore-locked` 是补迁之后的独立一步，只处理 `history_only` 来源：锁定谱面在旧当前里有、
在现有当前里**整行缺失**的，按旧值插回；现有当前里还在但数值不同的只进报告，不改写。

补迁在一个事务里完成，可重复执行；默认试运行（事务回滚，只出报告），`--apply` 才提交。
`--survey` 是不加锁的只读快照，可直接对运行中的库执行。事务结束前会自检：恢复的来源能按
旧 token 读出当前文档，`history_only` 来源的 token 未变；任何一项不成立则整笔回滚。
报告里仍有 `unexplained` 或未处理的 `repairable` 时退出码为 3。

## 验证

合成旧库（服务器上一次性 PostgreSQL 16.16，已销毁）：`tests/da2/test_slim_backfill.py`
6 项通过。

- 同一条旧 SQL，`da2_score_app` 读到被取代封印的来源，管理连接读不到；`legacy` 规则在
  两种连接上结果一致。
- 按切换时的 JOIN 迁移 → 这批来源被排除；补迁后当前成绩、token、sequence（接续恢复位置）、
  历史清单、每日测量引用全部恢复；再跑一次无变化。
- “按切换时的规则迁移 + 补迁”与“用修正规则直接迁移”的 `score_source`、`chart_score`、
  `score_snapshot`、`daily_measurement` 逐行相同。
- 已重新拉取的来源只补历史；已删除的来源不复活；`--source` 只处理指定来源。
- 未被 `native_origin` 取代的封印仍然生效，该类来源保持排除（旧运行时同样拒绝）。
- 已重新拉取的来源里缺失的锁定谱面被补回，仍存在但数值不同的保持现值，其他来源不受影响。

QA 快照（`/var/lib/taiko-da2-slim-qa`，克隆为 `taiko_da2_backfill` 后执行，原 QA 库未改）：

| 项 | 结果 |
| --- | --- |
| 补迁 | 198 个来源（real 195、merged 2、manual 1）、`chart_score` 191,764 行、快照 21,600 个、每日测量重映射 898 行、重复基线抑制 3 个；146 秒 |
| 未映射 | 2 条（一个 merged 来源的 song 1551，与原迁移已知的未映射项同类）；anomaly 0 |
| 重复执行 | 候选 0，无变化 |
| `validate` | 当前成绩 2,041 / 2,041，失败 0，字段/根差异 0；观察 29,466 / 29,466，恢复历史 49,045 / 49,045 |
| `validate_history` | 历史文件 58,963 / 58,963，名称差异 0，样本 100 / 100 |
| `validate_sources` | 2,041 / 2,041，digest/mtime/ctime/writer/account/head 差异全部 0 |
| `validate_cohort` | 成员 1,670 / 1,670，rating 726 / 726 相等，lock/edit/mixed 集合相等 |
| 运行时角色读取 | 2258735 以 `da2_score_app` 读出 1,491 首、969 个历史文件，commit 为旧 head `39a1f22f…` |

2,041 正好等于 §1.2 里 `current_present=true` 的行数：修正后不存在“标记为有当前、读者却不认”
的来源。原验证的 1,843、1,475、538 分别少了这批用户。

## 生产执行结果

2026-12-18 15:30–16:00（Asia/Shanghai），管理连接，run `f7871147-…`。服务未停机。

| 步骤 | 结果 |
| --- | --- |
| 勘察（只读） | 候选 202；31 个 `not_in_run` |
| 试运行（回滚） | 202 个（restore 194、history_only 8），anomaly 0，自检通过；168 秒 |
| 提交 | 同上：`chart_score` 187,009 行、快照 21,704 个、每日测量重映射 924 行、重复基线抑制 3 个、未映射 2 条；152 秒 |
| 重复执行 | 候选 0，无变化 |
| 补迁后 | 有当前成绩的来源 1,849 → 2,043；excluded 225 → 31（全部为 `not_in_run`） |
| 锁定谱面 | 1 个来源（2258735）的 2 张锁定谱面在重新拉取后的当前里缺失，`--restore-locked` 已按旧值补回（1,489 → 1,491 首）；无“存在但数值不同”的情况 |

生产验证在只读事务中执行。切换后已有 11 个来源被运行时更新过，它们的新当前本来就与旧表
不同，因此对比结果不是全零；逐项核对后差异全部落在这 11 个来源上：

| 项 | 结果 |
| --- | --- |
| `validate` | 来源 2,043 / 2,043，`old_only`/`new_only` 为空，`superseded_seal.missing_new_current` 为空，失败 0；缺失 28 行 = 已知未映射 26 行（切换时 24 + 本次 2）+ 2258735 当时缺失的 2 张锁定谱面（随后已补回）；字段差异只出现在运行时更新过的来源 |
| `validate_history` | 历史文件旧 59,096 / 新 59,106，名称差异 10 个，全部是运行时更新来源新增的那一次；样本 100 / 100 |
| `validate_sources` | 2,043 / 2,043；digest/mtime/ctime 差异各 10、head 差异 9，全部是运行时更新来源；writer/account 差异 0 |
| `validate_cohort` | 成员 1,671 / 1,671，missing/extra 0，lock/edit/mixed 集合相等；rating 728 / 728，其中 4 个不同，全部是运行时更新来源 |
| 运行时角色读取 | 抽查的恢复来源以 `da2_score_app` 均能读出当前文档和历史清单；2258735 为 1,491 首、970 个历史文件 |

### 补迁之后才暴露的两处关联状态

补迁只写六表，但另有两处状态按“发布身份”引用来源，补回当前成绩后它们才开始对不上。两处都在
补迁当天处理，之后 Bot 与 worker 日志中的对应报错归零。

**推荐状态的成绩指纹。** `portfolio.live_batches` / `live_publication_head` 记录
(snapshot, sequence, fingerprint)，fingerprint 是当前文档的摘要。六表按规范行序重建文档，旧摘要
对不上，预计算每次都以 `conflicting publication identity` 失败并重试（15:40 起约每分钟 180 条）。
切换当天上午对当时有效的 49 个 scope 做过同样的迁移，补回的来源没有经过那一步。
`maintenance/da2/production/portfolio_fingerprints.py` 把 snapshot 仍等于六表提交的行对齐过去：
48 个发布头 + 2 个批次，全部只改 fingerprint，sequence 无一不同（恢复出的发布身份与旧运行时
一致）；改动前的行存在报告里。16:44 起该报错为 0。

**已重新拉取来源的发布链。** 被排除期间重新拉取的来源没有清单，运行时从合成的 adoption 父提交
起了一条新链（sequence 1）。补回旧头部（sequence 20–42）后，按 (sequence, commit) 跟踪来源的
消费者认为新发布“不是所跟踪发布的后代”：其中 4 个开启推荐的账号的 `portfolio.observe` 一直
pending，worker 每轮 `publication deferred`，Bot 每分钟 8 条 `catch-up failed`。
`backfill --rebase-runtime` 把这些提交接到旧头部之后：sequence 加上旧头部的 sequence，第一个
提交的 parent 改为旧头部；commit id、快照键、token、成绩行不变。8 个来源、10 个提交、20 个快照。
16:51 起 `portfolio.outbox` 389 条全部 delivered，worker 无推迟。

切换以来的全部 15 次成绩更新可以印证用户看到的现象：这 8 个来源在被排除期间的那次更新，历史里
写的是整份全量（没有“之前的成绩”可比，所以不显示增量）；补迁后它们的更新（16:17、16:26）已经是
增量。其余来源的更新一直是增量。

### 0.48.6

- `taiko-da2-practice` 的 `planned()` 改读 `da2_slim`，不再查冻结的旧表；去掉每次运行物化的
  `songs/song_data.json`。上线后首次运行 `practice 14 {'unconfirmed': 13, 'synchronized': 1}`
  —— 多出的 1 个是切换后一直看不到的新提交；之后稳定为 13 个 unconfirmed（这些账号没有唯一的
  当前绑定，行为与切换前相同）。
- 制品 `/opt/taiko-da2/bot-0.48.6-2a42ce9fbc`，SHA-256
  `2a42ce9fbc65baa0b9d42c8d95cc31ac0a2c81972974b157eb11e8d99bfae029`；17:00 发布，26 秒，
  Bot/worker/timer/sync 各重启一次，Viewer 未动。
- 制品由 `maintenance/da2/production/build_artifact.py` 构建：上一版制品加源码差异。用 0.48.4
  制品和 0.48.5 源码重建，摘要与线上 0.48.5 相同。

报告在服务器 `/var/lib/taiko-da2-cutover-20261218/reports/backfill/`（含来源 ID，不入库）。

## 生产操作步骤

管理连接为 `taiko-pg` 系统用户经 peer 映射到 `taiko_db_admin`，run 为
`f7871147-2b02-4316-a7df-3dd104669a0f`。

1. **勘察**（只读、不加锁）：`python -m da2.slim.backfill --service <admin> --run-id <run>
   --report <path> --survey`。核对 `repairable`、`skipped`、`still_excluded`。
2. **试运行**：去掉 `--survey`。事务会回滚，但执行期间持有各候选来源的 admission 锁
   （QA 上约 2.5 分钟），这些账号的成绩更新会排队等待。核对报告与自检。
3. **提交**：加 `--apply`。完成后再跑一次，候选应为 0。
4. **后续步骤**：`backfill --restore-locked`、`backfill --rebase-runtime`（各自先试运行），再跑
   `maintenance/da2/production/portfolio_fingerprints.py`（同样默认试运行）。
5. **验证**：在只读事务中跑 `validate`（带 `--migration-report`，内容为切换与补迁两份报告的
   `unmapped` 合并）、`validate_history`、`validate_sources`、`validate_cohort`；差异只应出现在
   切换后被运行时更新过的来源上。抽查若干来源以运行时角色读取，并确认 Bot/worker 日志里没有
   `conflicting publication identity` 与 `publication deferred`。
6. 旧 `score.*` 表在补迁和验证完成前不得清理。

回滚：补迁只新增 `legacy-*` 快照、为原本无当前的来源写入 `chart_score` 和 `extra`，并重映射
这些来源的 `daily_measurement` 引用；旧表不动。提交前事务失败即整笔回滚。

## 已知边界

- **8 个已重新拉取的来源**：补回的是历史文件，当前成绩保持切换后的那次全量拉取；发布链已接回
  旧头部。那次拉取在历史里留下的是一份全量文件而不是增量，这一点不改写。游戏端当时没有返回、
  又未被锁定的谱面不补回（旧流程下一次全量更新同样会丢弃它们）；锁定谱面按上文规则处理。
- **重新迁移未在真实数据上重跑**：`migrate()` 的重构由合成库回归覆盖（含与补迁结果逐行相等），
  真实数据上验证的是补迁路径复用的同一批函数。
- **未映射成绩**：旧当前文档里曲库已不存在的曲号/难度不写入 `chart_score`，与原迁移对其他
  来源的处理一致，逐条记在报告的 `unmapped`。
- **31 个只在旧 manifest run 出现的身份**：属于被隔离的旧批次，旧运行时同样不读，不在本次
  范围内。
- **OurTaiko 导出**：`scripts/ourtaiko_handoff/export.py` 只导出 `current_present=true` 的来源。
  补迁完成前导出会漏掉这批用户，必须先补迁再导出。
