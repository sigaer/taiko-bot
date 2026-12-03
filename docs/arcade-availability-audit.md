# 街机上下架整理与 API 证据链

**当前口径（2026-12-03 用户确认）**：国行当前在架状态以华立完整 API 曲表为准。
API 返回的五首争议曲继续归为国行在架，海外公告/Wiki 标记仅作为独立地区证据保留。
下文第一、二阶段的记录是历史调查结果；有关国行优先级的旧建议由文末第三阶段取代。
第三阶段已经接入候选日更代码，尚未部署生产。

## 第一阶段：只读审计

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
09:42 的 `song_data_raw.json` 均仍标为国行在架。这是初次审计时发现的冲突；
同日后续实时接口和国行更新履历核验见下文。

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

## 第二阶段：日期与国行证据（2026-12-03）

### 五首曲目的国行状态

对 ID 666、1059、1244、1251、1252，目前证据支持“国行更新履历记载已下架，但实时接口保留条目”。
机台是否仍可选曲尚未实测，因此不能把这次核验表述为已在国行机台确认下架。

- 日本官方公告的生效时间为 **2026-11-20 07:00 JST**。
- [国行更新履历](https://wikiwiki.jp/taiko-fumen/作品/新AC中国版/アップデート履歴)第 62 次更新明确列出同五首曲目，记载北京时间 **2026-11-20 06:00** 下架。
- 该履历引用的[华立微信公告](https://mp.weixin.qq.com/s/ah47u15A5ha4IHI9R4HPaw)在本次访问中返回验证页，未读到正文。因此国行日期仍标为**二手证据**，不能称为已核实国行一手公告。
- 北京时间 12 月 3 日 13:36 起，对 `https://wl-taiko.wahlap.net/api/user/all/songs` 分别使用 `isPlayed=true`、`false`、省略参数，三次均返回 1,327 行、1,131 个唯一 ID，均含这五首。1251/1252 跨分类重复出现，不能重复计数。
- 在线只读查询使用现有凭据；仅保存公共曲目字段、查询时间与条数，不保存 token、玩家成绩或个资。

这说明问题不限于本地缓存过期或 `isPlayed` 参数。当前更新链路
`_merge_wahlap_song_without_roll_metadata()` 将接口返回条目标为 `SHELF_STATUS_UP`；
接口成员资格与“现在能在机台选曲”须分开，后续应在统一状态整理处消费有地区范围的日期证据。
本阶段未修改生产更新器或 `shelf_status`。

### 可复现的日期核验

新增纯解析/关联模块 `arcade_removal_evidence.py` 和只读入口 `arcade_removal_audit.py`。
输入沿用第一阶段报告及同一 SHA-256 的主曲库，再加上公开删除曲表、官方公告 RSS 文本、
经过逐条核验的观察记录。主曲库与第一阶段哈希不同直接拒绝，避免把旧身份结论套到新数据。

- 删除曲表按曲名、单双打标记和五档难度关联；同名同难度多编号拒绝。只在街机范围内查重，不受其他平台的同曲副本影响。
- 官方正文必须明确给出不能继续游玩的日期和曲名列表，且与删除曲表日期一致，才提升为 `dated_primary`。挑战状停止创建时间、个人页面清理时间、文章发布时间均不当作下架时间。
- 日本公告保留 `+09:00` 与 `jp_arcade` 范围。国行结论写在独立观察字段，未由日本公告自动推断。
- 支持明确“包含双打”的公告；不把一般括号、异变后缀、限定标签或振假名统一删掉。跨行导致标题不完整的公告列为人工核验项。
- `effective` 仅指该历史事件的时间已经到达，**不是当前仍下架**。未来事件标 `scheduled`；再次收录和活动模式另列观察。
- 人工观察必须绑定当前 ID 和原始标题，含来源及局限；不会覆盖自动关联结果或写回曲库。

本次官方 RSS 收集了 80 篇检索到的历史文章，覆盖 2017—2026 年；未声明其覆盖全部公告。
Wiki 删除曲表由网页工具返回的 304 行带行号片段重建，逐行检查无缺失、无冲突；
`removals-reconstructed-source.txt` 是重建文本，不是原始 HTTP 响应字节。
RSS 原始 XML、获取时间、哈希、网页摘录和人工观察均留在外部证据目录，不提交进 Git。

用上一节同一 QA 包装器执行下面命令：

```bash
/opt/taiko-bot/current/bin/python -m taiko_bot.offline.arcade_removal_audit \
  --catalog /home/sigaer/taiko/songs/song_data.json \
  --audit /var/tmp/taiko-arcade-availability-20261203/audit-final/report.json \
  --wiki-text /var/tmp/taiko-arcade-evidence-20261203/removals-reconstructed-source.txt \
  --wiki-source 'https://wikiwiki.jp/taiko-fumen/作品/新AC/サヨナラ曲' \
  --notices /var/tmp/taiko-arcade-evidence-20261203/official-notice-posts.json \
  --observations /var/tmp/taiko-arcade-evidence-20261203/observations.json \
  --as-of 2026-12-03T14:00:00+08:00 \
  --output /var/tmp/taiko-arcade-evidence-report-NEW
```

输出为 `report.json`、`review.csv` 和 `summary.json`。输入只读、限 32 MiB，生成前再次核对哈希；
输出目录必须新建且位于输入目录之外。CSV 同样防公式注入。没有任何 apply/publish 参数。

### 不能混入普通下架的记录

1. **16 条特殊模式记录**：1471–1479、1482、1484–1489，分别是教程、复活连打、特殊音源、异变谱面和第 1～4 把钥匙。
   [官方活动说明](https://taiko-ch.net/blog/?p=16167)明确不包含中国大陆。
   社区曲目资料多记载配信结束日期 **2026-09-01**；没有取得官方结束公告。
   1478/1479/1488 的独立日期页仍缺失，日期仅有同活动资料的推断；1482 页面抓取版本仍标“予定”，均在 CSV 中单独标注。
2. **两条改名/再次收录候选**：1480、1481 的 Wiki 同编号分别为 `エール・エクス・マキナ♡`、`ダーク・エクス・マキナ！`，未标删除；官网普通列表曲名与五档难度吻合。
   [官方资讯](https://taiko-ch.net/topics/)的 2026-09-28 条目也列出二曲。旧“異変”标题不能导致它们被误判为当前下架。
3. **1494 标题混入振假名**：本地 `好きすぎて滅めつ！` 与 Wiki 1494 的 `好きすぎて滅！` 对应，五档难度 2/3/3/6/9 亦与官网一致；可列海外在架候选，先保留标题修正证据。
4. **369 季节限定**：国行更新履历记载 2026-11-26～2027-01-15 开放《ジングルベル第765番》并新增里谱；实时接口未返回，需单独核验限定开放规则，不能因缺项视为永久下架。
5. **平台/身份问题**：23《Campus mode!!》、1340《ビビデバ》目前找到的资料只列家用平台；295 只查到旧 AC14 收录；674 只查到旧 AC15 段位限定收录。这些均不能直接当作虹版普通曲下架。
6. **难度问题**：464 的本地五档难度与删除曲表不同；901 双打《We Will Rock You》五档全缺。相应日本下架公告日期分别为 2023-07-23、2022-05-21，但未绕过身份检查自动关联。

后续接入应将“地区”“普通选曲/特殊模式”“有效期”“改名或再次收录”“证据等级”一起保留。
不能仅把 `isDeleted` 或接口成员资格压成一个全局在架布尔值。

### 本轮交付数量与剩余缺口

| 原始清单 | 本次补证结果 |
| --- | --- |
| 84 条下架候选 | 68 条普通曲补齐日本官方下架日期；16 条另列特殊模式记录 |
| 81 条待确认 | 71 条补齐日期（68 条官方正文吻合，3 条保留二手等级）；3 条标题修正/改名收录候选；7 条平台、难度或季节开放问题 |
| 5 条国行冲突 | 同日日本官方下架公告、国行更新履历日期、实时接口保留条目均已记录；国行机台与微信正文仍未独立核实 |

3 条二手日期记录为：289《やってみよう》与 528《スカッとばあちゃんの歌》（2020-06-23，未找到官方删除正文）；
912《ヒーリングっど♥プリキュア Touch!!》（2022-03-24，[官方正文](https://taiko-ch.net/blog/?p=7298)纯文本标题缺少心形且跨行，未放宽自动匹配）。
16 条特殊模式的日期证据强度和缺口详见各条观察，不能算作 16 条已由官方确认日期的普通下架曲。

全库交叉检查另外找到了 **4 条原海外实装候选的历史下架事件**，一并纳入 CSV：

- 839《ただ君に晴れ》、1113《なにやってもうまくいかない》：日本官方下架日期均为 [2025-06-20](https://taiko-ch.net/blog/?p=14533)。
- 1089《阿修羅ちゃん》：日本官方下架日期为 [2025-03-23](https://taiko-ch.net/blog/?p=14057)。
- 上述三条旧结论仅基于 `isDeleted=0`，官网没有匹配项；应撤销无条件海外在架结论，改列有日期的日本下架候选，继续检查地区及再次收录。
- 853《ププッとフムッとかいけつダンス》：2021-08-24 曾下架，但 [2026 年更新公告](https://taiko-ch.net/blog/?p=16572)明确再次收录，日本 7 月 22 日、海外（不含中国大陆）7 月 23 日；当前官网也列为普通收录。不能据旧事件把它归为现在下架。

另有《Fairy Tale》《Say Something》《Yesterday》《開往早晨的午夜》《WOW》五条
[2026-12-16 07:00 JST 下架预告](https://taiko-ch.net/blog/?p=16962)，在 12 月 3 日报告中均保留为 `scheduled`。

最终制品：`/var/tmp/taiko-arcade-evidence-report-20261203-v2/`，`review.csv` 共 **179 条**：
原 165 条待整理、5 条国行冲突、4 条历史下架/再次收录核验、5 条未来下架预告。
完整 `report.json` 保留 1,459 条街机记录、输入哈希、逐条来源及解析器未支持的公告列表。
证据原件及 `evidence-checksums.json`：`/var/tmp/taiko-arcade-evidence-20261203/`。

**26 项定向测试通过**（原 15 项、新增 11 项），覆盖日本/北京时间生效边界、未来预告、
双打公告、同名不同难度、跨行曲名拒绝、版本限定公告拒绝、再次收录审查、观察身份绑定和输入字节不变。
实库报告生成成功，输入哈希保持一致。验收证据：
`/var/tmp/taiko-arcade-availability-20261203/qa-vault/runs/qa-e5b854a6901a/evidence/`。

最终验证时共享维护锁被其他素材扫描占用；用户明确指示“并行运行”后，本次直接使用同一
`qa_vault.py` 隔离执行器，保留 2/3 GiB 内存预算和 15 分钟任务上限，仅省略外层互斥锁。
这次授权不修改仓库的默认串行运行规范，也未中断其他任务。

## 第三阶段：华立权威国行状态与自动证据链

### 判定规则

1. **国行在架**：成功获取完整华立曲表后，曲目 ID 出现在响应中即为国行在架；`shelf_status=0`。
   海外 Wiki 删除标记、日版下架日期、网页缺项均不否决这一状态。
2. **国行缺席**：已知街机记录未出现在本次完整曲表，标 `shelf_status=1`，再查询独立的海外候选证据。
   这个值仅表示国行不在架，不自动表示全球下架或曾在国行上架。
3. **海外候选**：taiko.wiki API 的既有编号映射须通过曲名、单双打和 NAC 身份检查。
   `isDeleted=0/1` 分别形成 `overseas_only_candidate` / `removed_candidate`；缺失、歧义或异常值留为 `pending`。
   字段没有有效期，已发现有过时标记和特殊模式记录，故不提升为已确认全球上下架。
4. 家用/其他平台曲保留 `shelf_status=2`，不因低位编号或缺席 API 自动变成街机下架曲。
   若华立明确返回其已维护的历史编号，先通过主曲库 `legacy_ids` 解析，再按国行在架处理。

五首曲目（666、1059、1244、1251、1252）的最终分类统一为 **`cn_available`**；
`overseas.status=removed_candidate` 可以同时存在。第一阶段审计器也采用同样的国行优先级，
保留地区差异的问题说明，不再把整体分类改为 `conflict`。

### 单一采集与日更调用链

`wahlap_catalog.py` 是国行 API 完整快照的唯一采集实现，日更和单独的位置索引刷新共同复用。
请求 `POST /api/user/all/songs`，使用 `sort=1`、每页 3,000 行，不发送个人游玩筛选 `isPlayed`。
根据响应 `data.total` 顺序翻页，最多 10 页；总数计算包含跨分类重复记录，不能拿唯一 ID 数比较分页总数。

响应为空、缺少总数、少页、总数中途变化、重复整页、无效 ID/标题、超过页数预算或请求失败，
均在改变曲库和位置索引前中止。只有完整快照能支持“本次 API 没有这个 ID”的判断。
API 没有提供分页事务游标；总数检查不能证明多页读取期间绝无同总数的换曲，因此保留页摘要供核查。

`catalog_availability.py` 统一应用国行规则：先用于华立增量合并，再在 Wiki / OurTaiko 的身份合并完成后重新应用，
避免第三方平台属性将明确的国行 API 成员覆盖掉。它同时生成海外候选证据与分类变更报告。
谱面、资源、定数的原有补齐链路继续复用；国行原始合并结果和最终曲库使用现有原子 JSON 写入器。

```text
每日 09:42 update_taiko_music
  → 校验完整华立 API 快照
  → 历史 ID 归一化、国行位置索引、公共字段增量合并
  → 写入国行状态（shelf_status）
  → Wiki / OurTaiko 身份与谱面补充
  → 再次应用同一华立快照，生成 arcade_availability
  → 原子保存 song_data.json 和本次证据报告
  → 既有发布、资源与称号更新链路
```

Wiki 请求失败时沿用已有补充曲库，明确标 `freshness=cache`；只保留文件修改时间 `cache_mtime`，
不把它伪装成成功 API 查询时间。没有缓存时标 `unavailable`，不会阻断已经完整的国行判断。

### 存储契约

`song_data.json` 继续是统一曲库，原有 `shelf_status` 保持兼容。每条记录新增 `arcade_availability`：

- `classification`：`cn_available`、`overseas_only_candidate`、`removed_candidate`、`pending` 或 `non_arcade`。
- `cn`：状态、华立 endpoint、`observed_at`、`snapshot_sha256`、实际命中的原始 `api_ids`。
- `overseas`：候选状态、Wiki endpoint、快照摘要、获取时间/缓存标记、已核对的 Wiki 编号与原始删除/地区标记、拒绝或待确认原因。

本次完整证据存于 `logs/catalog_availability_report.json`，含华立请求条件、公共曲目行、分页摘要、
查询时间、完整性标记、唯一 ID 数、Wiki 来源元信息和分类变化。它是本次曲库的审计报告，不是第二套供业务读取的状态库。
各曲目以快照摘要关联报告；报告保留最近一次完整处理结果，不宣称是一份不可变的全历史档案。

华立采集只保留 ID、排序、曲名、副标题、分类、标签、开放日期和五档难度等公共字段，
不保存请求 token、完整响应、玩家成绩、游玩次数或个人 `isPlayed`。查询凭据只从既有配置在内存中读取。
没有新增 Viewer 数据集或改变 manifest；消费者仍从现有主曲库读取状态。

### 本轮只读验收

北京时间 **2026-12-03 14:15**，用候选采集与判定模块实际查询两个 API：

- 华立：1 页、1,327 行、1,131 个唯一 ID，完整性检查通过。
- taiko.wiki：本次实时查询成功，证据标 `live`。
- 分类：国行在架 1,131；仅海外候选 163；下架候选 84；待确认 81；其他平台 1,536。
- 五首争议曲均为 `cn_available`，独立保留 Wiki 删除候选；生产主曲库输入字节前后相同。

验收目录：`/var/tmp/taiko-arcade-api-20261203/result/`：
`summary.json` 为结果摘要，`report.json` 保存公共 API 证据，`catalog-evidence.json` 保存逐曲候选结果，
`wiki-source.json` 保存本次公共 Wiki 输入。未运行生产日更、OSS 发布或部署。

定向测试覆盖真实日更调用链的合成运行、分页完整性、重复分类去重、缺页时不写曲库、
跨平台合并后的华立优先级、历史编号、再次出现/缺席、Wiki 缓存时效、同名冲突、报告摘要和个人字段过滤。
运行使用现有 `qa_vault.py` 隔离；按用户已明确给出的“并行运行”授权省略外层共享锁。
pytest 只安装在 `/var/tmp/taiko-arcade-api-test-tools`，生产依赖未变更。

最终六个相关测试文件合计 **99 passed**；仅有现存 fuzzywuzzy 纯 Python 匹配器性能提示。
验证证据：`/var/tmp/taiko-arcade-availability-20261203/qa-vault/runs/qa-6990dee18944/evidence/`。
