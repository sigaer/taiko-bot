# 街机上下架整理：第一阶段只读审计

本阶段提供候选报告，不接入日更、不更改 Bot/Viewer 筛选、不发布生产曲库。
运行入口为 `python -m taiko_bot.offline.arcade_availability_audit`，没有 apply/publish 参数。

## 数据契约

- 主曲库中 `shelf_status=0/1` 为本阶段街机范围，`0` 只说明当前国行数据标记在架。
- 虹 ID 与 Wiki `songNo` 对齐，其次使用已经维护的 `wiki_song_nos`。
- 关联还必须通过曲名、单双打身份、新街机 `NAC` 标记检查。仅统一 Unicode 字形、空白、排版引号和连字符，不剥离限定/双打/异变标记。
- 同名但未关联的 Wiki 行只进入候选清单，不自动建立 ID 映射。多个同编号行或相互冲突的删除标记不能参与自动分类。
- `isDeleted=1` 产生 `removed_candidate`，不是确认全球下架。该字段没有生效日期，必须另查公告范围、日期以及重新收录情况。
- `isDeleted=0` 仅提供海外在架候选证据；`isAsiaBanned/isKrBanned` 单独保留，不解释为整体下架。
- 官网英文街机曲目表的八个分类页用于正向佐证。同名、五档难度和单双打身份必须一致；同名对应多个本地编号时不自动使用。
- 官网保留历史活动曲，因此 CAMPAIGN、SECRET、CODE 条目不能单独证明当前可玩。其他解禁标签也保留在报告中。
- 官网缺行、请求失败或字段缺失均不能推出下架。Wiki 删除标记与当前官网普通收录行冲突时返回待确认。
- 所有来源结论都是候选。`available/removed/unknown` 是报告内的候选状态，没有写入主曲库。

源码分为纯判定模块 `arcade_availability.py`、有界官网采集模块
`arcade_availability_sources.py`、只读 CLI/CSV 输出模块 `arcade_availability_audit.py`。

## 运行与制品

在 `/home/sigaer/taiko-bot` 运行，使用现有 memory 隔离入口，例如：

```bash
bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh \
  /opt/taiko-bot/current/bin/python -m taiko_bot.offline.arcade_availability_audit \
  --catalog /home/sigaer/taiko/songs/song_data.json \
  --wiki /home/sigaer/taiko/songs/taiko_song_database.json \
  --fetch-official \
  --output /var/tmp/taiko-arcade-availability-NEW/audit
```

输出目录必须不存在且不能位于任何输入文件目录内。复现时用
`--official-snapshot /绝对路径/official/snapshot.json` 替代 `--fetch-official`。
输入最大 32 MiB；官网按八页串行抓取，每页 2 MiB 上限及连接/读取超时。
任务总期限由 QA cgroup 的 15 分钟上限约束。

- `report.json`：全部街机候选、完整关联证据、问题代码、输入 SHA-256、生成时间；另外列出带旧街机 ID 的其他平台记录。
- `cn-absent.csv`：国行不在架清单，带中文分类、来源和待核验原因。
- `conflicts.csv`：国行在架与海外删除等来源冲突。
- `review.csv`：待确认、下架候选及来源冲突。
- `summary.json`：数量汇总。
- 抓取模式还保存 `official/*.html`、页面校验值及 `official/snapshot.json`，离线复现不重新抓取。

输入哈希在生成报告前复核，遇到并发更新直接中止。CSV 防止标题被表格软件作为公式执行。
原始曲库、官网页面、生成报告均不入 Git。没有读取玩家资料、成绩或配置。

## 2026-12-03 初次验收

当前生产快照较讨论时增加两条街机记录，实际范围为 1,459 条街机、328 条国行不在架。

| 国行不在架记录的候选分类 | 数量 |
| --- | ---: |
| 海外实装候选 | 163 |
| 下架候选，待核验日期 | 84 |
| 待确认 | 81 |

163 条海外实装候选中，142 条通过官网同名/难度检查，其余 21 条只有 Wiki 证据。
官网八页全部成功抓取；不同分类会重复列曲，不能把页面行数相加作为唯一曲目数。

审计同时发现国行在架记录中有五条 Wiki 删除标记：

| 虹 ID | 曲名 |
| --- | --- |
| 666 | ヒカリアレ |
| 1059 | 踊 |
| 1244 | CHEMY×STORY |
| 1251 | リヒト |
| 1252 | Neon Sign |

[官方 2026-10-14 公告](https://taiko-ch.net/blog/?p=16861) 为这五首给出的下架时间是
2026-11-20 07:00（公告日本当地时间）。12 月 3 日的主曲库和
09:42 的 `song_data_raw.json` 均仍标为国行在架。尚未通过国行实时接口或机台核实；
不能判断为国行已下架，也不能据此断言业务规则错误。后续应区分地区生效时间差、
接口保留历史条目以及同步问题，而不是直接以海外删除标记覆盖国行状态。

另有两条其他曲目带旧街机编号：`100409/十面相 colorful ver.`（旧 ID 165）和
`101444/Du-Du-Wa DO IT‼`（旧 ID 129）。只列为历史身份核验项，不自动迁回街机空间。

仍需核验的身份差异包括限定曲名前缀、`晚/晩` 字形、两首异变曲标题、振假名混入标题，
以及 Wiki 缺少 NAC 版本标记。报告保留拒绝理由，不用宽泛去标点规则掩盖差异。

制品路径：`/var/tmp/taiko-arcade-availability-20261203/audit-final/`。
官网原始证据：同级 `audit-v1/official/`。

15 项合成定向测试通过，包括只读 CLI、重复运行、身份冲突、单双打、地区限制、活动曲、
官网难度、来源冲突和输入字节保留。真实运行只读取上述公共曲库及官网。
QA 证据：`/var/tmp/taiko-arcade-availability-20261203/qa-vault/runs/qa-953aeae80fc4/evidence/`。

本机默认 QA vault 为 0770，被既有 runner 的 0700 检查拒绝。本次没有更改原目录权限，
使用同一个 `qa_vault.py --vault-root` 参数和同一维护锁执行：

```bash
flock -n /run/lock/taiko-memory-qa.lock \
  /usr/bin/python3 /home/sigaer/taiko/taiko-forum/scripts/memory/qa_vault.py \
  --vault-root /var/tmp/taiko-arcade-availability-20261203/qa-vault \
  -- /绝对路径/命令 参数
```

## 后续工作包

1. 核实五条国行在架冲突的实际国行状态；确定是否需要修正国行上架判定的数据源。
2. 给 84 条下架候选补充公告来源、地区范围、生效时间和重新收录检查；为 81 条待确认项补证。
3. 加入经过审核的公告事件解析/导入和日期判定，测试未来下架、恢复收录和来源时效。当前审计器尚不消费公告事件，不得把候选直接发布为最终结果。
4. 在身份合并后的唯一位置接入状态整理；Bot/Viewer 共用主曲库事实，统一展示分类。国行 B30/进度等继续显式按国行在架范围计算。
5. 定向验证通过后，再走各自项目标准发布流程。此候选工作包没有修改生产默认或创建正式 Release。
