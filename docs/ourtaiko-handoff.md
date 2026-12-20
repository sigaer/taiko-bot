# OurTaiko 交接：曲库与成绩

taiko-bot 把曲库和玩家当前成绩交给 OurTaiko 的方式：**一个迁移文件**，在 PostgreSQL 上用 `psql` 执行一次，建表、建曲库、再把成绩按曲库导入。

- 表结构图：[ourtaiko-handoff.dbml](ourtaiko-handoff.dbml)（可贴到 dbdiagram.io 查看）
- 建表语句：[scripts/ourtaiko_handoff/schema.sql](../scripts/ourtaiko_handoff/schema.sql)
- 表定义的唯一来源：[scripts/ourtaiko_handoff/model.py](../scripts/ourtaiko_handoff/model.py)。DBML、建表语句和导出列都由它生成，测试会检查三者一致。
- 导出器：[scripts/ourtaiko_handoff/export.py](../scripts/ourtaiko_handoff/export.py)

## 五张表

| 表 | 一行是什么 | 主键 |
|---|---|---|
| `song` | 一首歌 | `id` |
| `chart` | 一首歌的一个难度的一侧 | `id`，另有唯一键 `(song_id, course, side)` |
| `song_external_id` | 曲目在其他体系里的一个编号 | `(namespace, external_id)` |
| `player` | 一个游戏账号 | `id` |
| `chart_score` | 一个账号在一张谱面上的当前成绩 | `(player_id, chart_id)` |

没有 JSON 列，每个字段的含义写在表和列的注释里（DBML 里是 note）。

和 OurTaiko 自己的曲库接上靠两列：

- `song.ourtaiko_id`：OurTaiko 的曲目 ID。
- `chart.ourtaiko_difficulty_id`：OurTaiko 曲目下 `difficulties[].id`。成绩经 `chart_score.chart_id → chart.ourtaiko_difficulty_id` 就落到 OurTaiko 的难度上。

这两列按导出时库里最新一版 OurTaiko 曲库名单计算，文件头注明用的是哪一版。

## 生成

```bash
python -m scripts.ourtaiko_handoff.export --source "<libpq 连接串>" --output handoff.sql
```

导出在一个只读快照里完成，不写源库。输出文件权限是仅本人可读，标准输出是一份 JSON 报告（行数、文件校验和、对不上 OurTaiko 的曲目和谱面清单）。

导出哪些账号的成绩由命令行决定：

| 参数 | 导出的账号 | `player.ourtaiko_user_id` |
|---|---|---|
| 都不给 | 无，只有曲库 | — |
| `--owners owners.csv` | 文件里列出的账号 | 文件给出的用户 |
| `--unclaimed` | 所有有当前成绩的账号 | 空，留给用户在 OurTaiko 认领 |
| 两个都给 | 所有有当前成绩的账号 | 文件里有的填上，其余为空 |

`owners.csv` 两列：`source_id,ourtaiko_user_id`（也接受同样字段的 JSON 数组）。文件里的账号如果没有可导出的当前成绩，导出直接失败。

`--schema` 指定目标 schema，默认 `taiko_bot`。

## 执行

```bash
psql -X -v ON_ERROR_STOP=1 -d <库> -f handoff.sql
```

- **一个事务**：建表、曲库、账号、成绩、核对都在里面，任何一步失败整体回滚。
- **自带核对**：文件末尾按导出时的行数核对五张表，对不上就报错回滚。
- **可重复执行**：曲库按主键更新；文件里出现的账号，其成绩整份替换；文件里没有的账号不动。
- **认领不会被冲掉**：目标库里已经填了 `ourtaiko_user_id` 的账号，再执行一份没带归属的文件时保留原值。

## 不交接的内容

- **历史快照**：只交当前成绩。
- **合并账号**：Bot 里把多个账号合并显示的那种账号是派生数据，只交组成它的真实账号。
- **昵称、头像、称号、段位、登录凭据**：都不在文件里。
- **演奏选项和音色**：未提列。

## 已知对不上的地方

以下数字来自 2026-12-20 对生产数据的一次全量导出（不含合并账号）。

### 3 首歌 OurTaiko 没有

`101620` 月光花、`101621` オトメロディー、`101622` 忙しい人のための「新曲」メドレー。都是手工录入的非街机曲，名下没有成绩。

### 46 张谱面 OurTaiko 没有对应难度

12,844 张谱面里 12,798 张能对到 OurTaiko 的难度，与 OurTaiko 名单里的难度总数相同，一一对应。剩下 46 张我们有、OurTaiko 没有，这些谱面上的成绩在 OurTaiko 那边补上难度之前无处可放：

| 曲目 | 缺的谱面 | 原因 | 涉及成绩 |
|---|---|---|---|
| 371 旋风ノ舞【天】 | 里（单人） | OurTaiko 只有里的双打两侧 | 819 |
| 1448 DAJARE de OSHARE | 鬼（单人） | OurTaiko 只有鬼的双打两侧 | 167 |
| 1189 两只老虎 | 简单、普通、困难 | OurTaiko 只有鬼 | 160 |
| 1372 王老先生有块地 | 简单、普通、困难 | OurTaiko 只有鬼 | 110 |
| 903 【双打】ミュージック・リボルバー | 简单到鬼（单人） | 双打专用曲，OurTaiko 只有两侧 | 6 |
| 904 【双打】Extreme MGG★★★ | 简单到鬼（单人） | 同上 | 5 |
| 28 Everyday, Katyusha | 鬼（单人） | OurTaiko 只有鬼的双打两侧 | 5 |
| 1397 LIMIT BREAK DREAMERS | 全部 4 张 | OurTaiko 有这首歌但没有任何难度 | 3 |
| 1549 キュートなキューたい | 全部 5 张 | 同上 | 2 |
| 1550 One Shot | 全部 5 张 | 同上 | 1 |
| 226 Kirame Kirari | 里 | OurTaiko 没有里 | 0 |
| 100033 LISTEN TO THE STEREO!! | 里 | OurTaiko 没有里 | 0 |
| 100071 バクチ・ダンサー | 简单（单人） | OurTaiko 只有简单的双打两侧 | 0 |
| 101620、101621、101622 | 各 4 张 | 曲目本身 OurTaiko 没有 | 0 |

合计 1,278 条成绩，占全部 1,329,844 条的不到千分之一。这些谱面仍然会导出，`ourtaiko_difficulty_id` 为空；每次导出的报告会重新列出当时的清单和成绩数。

两首【双打】曲的单人成绩是玩家单人游玩双打专用曲留下的，OurTaiko 要不要收、收到哪一侧，需要对方决定。

### 星级不一致

有 58 张谱面我们的星级和 OurTaiko 的不同。`chart.stars` 是我们的值；对应关系按（曲目，难度，侧）建立，不受星级影响。

## 还需要 OurTaiko 给出的

1. **用户归属怎么定**。库里能确定归属的账号很少（已关联 OurTaiko 登录的用户名下只有约 20 个账号），所以要么只导这一批，要么全量导入后让用户在 OurTaiko 认领账号。
2. **OurTaiko 自己的成绩表结构和用户 ID 类型**。这份文件落在独立的 schema 里，不碰 OurTaiko 现有的表；从这五张表写进 OurTaiko 自己的表，要等结构确定后再写。
3. **46 张谱面**是否补难度，以及【双打】曲的单人成绩怎么处理。

## 验证记录（2026-12-20）

- **测试**：`tests/da2/test_ourtaiko_handoff.py` 7 项通过，其中一项在一次性数据库里走完整流程：导出、`psql` 执行、重复执行、归属保留、源端删除的成绩被替换掉、核对失败时整体回滚。
- **生产数据演练**：只读导出全部账号（`--unclaimed`），3,002 首歌、12,844 张谱面、1,625 个外部编号、2,023 个账号、1,329,844 条成绩，文件 132 MB，导出 25 秒。
- **导入**：在与生产隔离的临时 PostgreSQL 16 实例上执行，空库 27 秒，原样再执行一次 37 秒，两次都成功，行数与报告一致。
- **与生产逐列对比**：排除导出后又同步过的 2 个账号，其余 1,328,157 条成绩的行数、十项数值与评价各自的合计、以及按（账号，曲目，难度，侧，最高分）排序拼接的 MD5，生产库与导入结果完全相同。
- 演练文件和临时实例已删除，没有任何数据离开服务器，生产库没有写入。
