# DA2 最终验收矩阵

## 2026-12-16 曲库切换、旧库恢复检查与推荐上线

截至上海时间 18:38，以下结果更新同日较早的存储盘点。Bot 已发布 0.47.3，正式曲库已切换。旧 ESE 仅收缩工作区，保留全部历史。

### 磁盘对账

使用 df -B1 记录可用字节，目录按实际分配块计算。旧库、正式曲库均在系统盘 ext4，正式链接与其目标只算一次。清理对象单链接、不同 inode，无共享块或借用对象库。没有向数据盘转移文件。

|范围|开始 B|结束 B|可用量变化 B|
|---|---:|---:|---:|
|系统盘 /dev/vda1，18:07:04 至 18:38:11|70,314,070,016|80,780,238,848|+10,466,168,832|
|数据盘 /dev/vdb，18:07:17 至 18:38:11|31,840,952,320|31,834,202,112|−6,750,208|
|旧 ESE 工作区，排除 .git|10,667,773,952|1,122,304|+10,666,651,648|
|旧 OurTaiko 目录|43,941,888|131,072|+43,810,816|
|旧 ESE .git 总占用|10,724,790,272|10,724,802,560|−12,288|
|其中 .git/objects|10,700,947,456|10,700,947,456|0|
|其中 .git/lfs/objects|22,765,568|22,765,568|0|

- 两个目录收缩共释放 10,710,462,464 B（9.975 GiB），含文件和目录块。此前 9.964 GiB 只统计重复文件。18:27 同卷隔离复验后，收缩窗口内系统盘可用量从 70,150,668,288 到 80,860,876,800 B。
- 清理前后 git count-objects -vH 均为 5 包、55,627 个打包对象、9.96 GiB、0 个松散对象，最大 .pack 本身 10,699,018,465 B。普通对象独立占用成立。两项子目录均已包含在 .git，早先清退的 9.90 GiB LFS 不计入本轮。
- 临时镜像、恢复样本和测试文件位于 tmpfs，已清除。系统盘上两个未用构建和过渡版共 25,264,128 B 均为本轮生成后清除，起止净贡献 0。最终制品占 8,413,184 B。扣除目录释放、Git 元数据增长和制品，系统盘其余净变化为 −235,868,160 B，含同期业务、日志、ACL、代码与文件系统开销，未逐写入归因。数据盘无清理。最终系统盘净增加 9.747 GiB。

### 上游与回退

旧库 /home/sigaer/git/ESE_autosync 原本为浅库并启用 blob 过滤。未发现第二工作树、外借对象、依赖进程、stash、额外脚本、未提交或未跟踪及忽略文件。原有配置、LFS 钩子及引用均保留。上游 https://ese.tjadataba.se/ESE/ESE 的公布引用含三个分支、PR 引用、无标签。独立获取提交图，无本地对象复用，未限制深度，过滤 blob。将公布引用可达的 1,085 个提交与本地包含 reflog 和未挂引用对象的 1,062 个提交核对，有 1 个不在公布历史内。

|本地引用|完整 SHA|结论|
|---|---|---|
|HEAD、master、origin/HEAD、origin/master|8b1384c6c08806bbca0d2e887fe13fc813a7204c|上游 master 及正式 revision 9fcc8cb26dc13f01254935aa510cb469c97c0f5d 的直接父提交|
|refs/taiko-ese-backups/20261122_001659_049280|cb01aa31e7ff0edb4a61b759d8b7c791a387dcd6|非快进更新前的回退快照。按 SHA 可临时取到，独立库 fsck 显示悬空。上游同题修订树不同，不能保证长期恢复|

未过滤的独立镜像遇到上游错误及超时，未完成全对象校验。独立提交图和抽样成功不足以判为完整恢复。真实 LFS 批接口取回并核对 362 个不同 OID，包括工作区 2,937 个唯一音频中的 360 个和下列两项。其余 2,577 个工作区 OID 未完成远端验证，例如 `001b6e3807b3d0d4fb9f908e15aedb23102ddbe9c9310bb6f41c13e9d0bdb6e0`。回退版也未完成全量恢复。两份残留原件均无旧工作区副本，下载长度、SHA-256 与本地相符，随仓库保留。目录分配量含空目录。

|LFS OID|文件字节|
|---|---:|
|9ae574f258546f762981c1f4d1de014298a948c41e748fa5943833813a5397d8|2,005,699|
|216489eafd2a113be76a04416b95ac82a9afdd663fa843d745cb0c45927d7ffc|7,936,449|

独立取回的代表 TJA 已经 Core 解析。代表音频 `5f32c92b56fd870e5f37a45c0db620015ab8a134faf8f8f66c2b01abfd5c67d8` 共 2,287,129 B，与回退版普通 Git blob 内容一致，完整解码通过。未改动远端。

### 曲库、权限与恢复步骤

- 正式入口 /opt/taiko-da2/runtime/charts 指向 /opt/taiko-da2/final-1214/charts。Bot 从 PG 读取歌曲和定数，Viewer 与 Makina 读取正式谱面。日更单独使用 /var/lib/taiko-da2-ese/git，保留 ese-published 的 revision 和 retained。索引、定数、谱面修复、音频同步、研究、首次发布工具已切换。开发下载另用临时目录，正式目录禁止作为下载目标。三份主机独立研究脚本同步更新，历史实验输入未重建。
- 收缩前运行 check_ese.py 并复核 Git 内容、指针、正式文件路径与摘要。ESE 2,993 份 TJA 和 2,938 份 OGG 一致，正式库另有 8 份新增。OurTaiko 13 份 TJA 和 13 份音频一致。七份独有 TJA 保留在原目录，仅原范围可见，全部解析并核对 WAVE，未加入公开索引。详见 [Makina 安装与权限](production/makina/README.md)。
- 旧 ESE 整树与 OurTaiko 重复文件同卷移开后重启 Makina 并核对原身份只读。两次隔离原地更新后新内容生效，旧解析器退出。生产最内层 taiko-tja-read 看到 ESE 5,939 个文件、OurTaiko 33 个文件，均不可写。放行群内请求，群外返回 403。未等下一次自然日更。
- 下表为鬼谱。切换前、移开旧库时及发布后原查询路径与事件摘要一致。Viewer 两包实际下载、解压及音频解码通过，浏览器进入练习并触发音频播放。核对 Bot 只读曲库及定数，没有向真实 QQ 发消息。

|歌曲|相对路径|音符 / 事件|主定数|事件 SHA-256|
|---|---|---:|---:|---|
|463 幽玄之乱|ese/09 Namco Original/Yuugen no Ran/Yuugen no Ran.tja|1,262 / 1,272|15.382243|d48d3b2dafe6bae192a613e722f8087713900b2b9b88263788bbd0df22f1923a|
|1500 LUMINΔ|ourtaiko/8c7af0064b984ab0a6a4b6f75f21d877/cdce5b5088564ebcc6e87d7a87ae4b5e3d56f62d1ba25ac97af98fec9749e186.tja|728 / 764|7.306911|6e1c575c7366f26941a43a97b54ae49957ba33927085715f3e01e9897ea996b3|

旧 ESE 保留 non-cone 稀疏检出，现有 .git/info/sparse-checkout 只选八个 box.def 和一个 loading.png。回退时先确认旧库洁净且 HEAD 如上，预留空间。以 root 在旧库执行以下命令恢复八个原分类的普通文件和 LFS 指针。

```bash
git ls-tree -d --name-only HEAD | grep -E '^0[1-79] ' | sed 's|^|/|;s|$|/|' |
  GIT_LFS_SKIP_SMUDGE=1 git sparse-checkout set --no-cone --stdin
```

逐项读取索引中的指针，优先从正式库同路径取音频，若有更新则从 retained 或已验证的上游补齐。按 OID 和长度校验后只替换相应指针，避免覆盖本地编辑。若需要恢复旧 LFS 缓存，原主机归档目录 /root/da2-space-1216 的 archived.py restore 也支持从同摘要正式文件恢复。旧 OurTaiko 按相同相对路径补回 26 项，保留七个原件，保持原属主和只读访问范围。重跑曲库比较后才可恢复 dcadfcf 的 adapter.py 和原隔离脚本，单独重启 Makina。未重新展开整树。

### 普通推荐与 Makina

所有时间单位为毫秒，斜线两侧为中位数与最慢样本。只读 PG 输入、隔离批次和实际计算进程分别测量，未向真实玩家结算，未计 QQ 传输。普通推荐继续用 R3。实测同一 380 条成绩快照，冻结版与上线算法交替 8 次，首轮单列，热读各 4 和 3 次。展示的 12 项及顺序摘要每次一致。复用计算进程内按公开内容版本校验的节奏资料，减少重复反序列化。近邻计算减少中间列表。没有缓存玩家预测或添加服务。

|首次生成分段|冻结版热读|上线算法热读|
|---|---:|---:|
|准备候选输入|3,511 / 3,755|2,758 / 3,411|
|其中公开材料|320 / 325|54 / 56|
|其中同水平样本|1,123 / 1,316|1,061 / 1,092|
|生成候选池，含预测|5,319 / 5,771|4,496 / 5,476|
|其中预测|3,970 / 4,842|3,609 / 4,501|
|筛选和排序|14.3 / 15.2|15.2 / 18.5|
|绘图|299 / 313|302 / 314|
|响应编码|1.39 / 1.76|1.41 / 1.83|
|生成到出图总计|9,239 / 9,902|8,317 / 8,389|

各分段独立取中位数，内含项不可累加。首轮冷生成含图冻结版 14.94 秒、候选 21.73 秒，来自不同进程与负载，未证实冷启动提速。以上总计不含初始成绩读取、写入与传输。正式安装版另测 PG 成绩读取 45.76、曲库和参考初始化 866.72。用原 CalculationWorker 连续计算四次，每次 62 个候选、336 个有同水平资料的谱面，冷 16.84 秒，热 5.75 / 7.47 秒，仅计算部分。已有推荐单的 PG 只读加载首次 10.67，随后 7.75 / 7.90。

|隔离操作，十次，真实绘图|总耗时|其中绘图|其中编码|
|---|---:|---:|---:|
|首次查看预置候选池|425 / 2,145|319 / 2,015|1.09 / 1.64|
|查看原单|359 / 593|338 / 543|1.41 / 2.37|
|模拟同步后查看|391 / 456|357 / 418|1.81 / 13.12|
|明确换批，两张图|831 / 1,414|654 / 1,083|3.19 / 11.59|
|再次明确换批，两张图|671 / 975|538 / 793|2.59 / 3.06|

查看与同步后查看保持原批次，无重新生成。九项显示完成，旧式周任务 0，本周独立奖励机会使用 9/12。奖励记录数含成长阶段，不能等同任务数。Makina 另测五次含图反馈 342 / 786，其中准备 30 / 46、出图 311 / 739、编码 0.61 / 0.97。重复操作、跨周、同步失败、结算一次和回退走隔离回归。

### V2 综合与六维

基线 dcadfcf，合入 2009f1d、5cafe3f、b048c75、fbe4df9 后调整两点目标的排序。先按正式 B20 加权替换验证正收益，只有榜外曲获跨曲参照支持才调整顺序。参照需要不同曲族、相同难度、相近物量，三个其他曲族各自满足分数、准确率、不可率、Rating 和全部六维要求。详见[原指令的排序说明](../../docs/recommendation-v2-overall.md)。

同一授权快照、曲库和目标下，三个主要样本分别交替四轮，其余单轮。表中前五和前二十按集合比较，榜外按当前 B20 曲谱身份判断。每份新旧列表的每一行均独立按完整成绩复算，净收益全部为正。另两个有效目标为空的稀疏样本两版均为空。

|成绩条数|综合试算冻结版 → 最终版|前五相同数|前二十相同数|榜外前五|榜外前二十|单曲净收益中位数，两版相同|
|---:|---:|---:|---:|---:|---:|---:|
|63|13.61 / 14.42 → 11.95 / 12.31|5|20|0|1|0.006770|
|170|32.29 → 26.40|5|20|0|2|0.006502|
|380|66.66 / 78.98 → 47.31 / 47.82|5|20|0|0|0.012399|
|610|89.02 → 62.02|5|19|0|0 → 1|0.007613|
|872|236.18 → 150.51|5|19|0|3 → 4|0.008882|
|1,120|301.26 → 195.68|5|18|1|4 → 5|0.009413|
|1,261|303.87 → 199.08|5|20|0|2|0.005634|
|1,450|384.41 / 416.04 → 249.81 / 255.61|5|20|1|3|0.009493|
|1,519|291.80 → 228.16|5|20|1|5|0.013093|

- 610 条组中，冰龙 +2 个百分点、净增 0.000566、主要要求手速，替换软软战车 +0.5、0.000402、体力。较大提升有个人先例且收益略高。
- 872 条组中，8OROCHI +1、0.000259 替换顶 +0.5、0.005338，主要要求均为爆发。1,120 条组换入 Connect Colours 和电脑幻夜之星言咏唱，各 +1、收益 0.001975 和 0.000047，主要要求手速。换出 Central Dogma Pt.1 与神龙，各 +0.5、收益 0.005521 和 0.005308，主要要求节奏。这里用个人已展示的能力换取更有参照的练习目标，理论收益有所下降。最吃力一维按目标得点与个人 B20 该维中位数的比值判断。尚无真实练习效果数据。
- 普通 R3 的个人预测和同水平分数材料在 PB 等候选环节参与，实测另一个稀疏样本只有 4 谱具备同水平材料。综合入口没有可配对的目标判定组合或成功率证据，未把分数分位换成准确率或概率，也不逐曲查库。六个单维算法不变。
- 正式安装版 380 条，预载曲库后测试原命令的解析和选曲，不含绘图。裸 v2 首次 333.58，随后 74.11、71.34。综合 20 为 66.99 / 72.66，综合Rating 为 64.08 / 65.45，rating 为 58.86 / 65.65。四种写法逐行一致。体力 90 / 124，手速 84 / 102，爆发 112 / 130，精度 109 / 126，节奏 87 / 118，复合 91 / 118。

### 上线与边界

从 migration/da2-postgresql 的 dcadfcfcc84cda5b7f02f3abaeca57a1e3597ea1 接入候选，保留 Hiroba 整曲和分段保护。推荐 unit 16 项、center 与 client 出图通过，Makina 两组分别 40、97 项通过。定向 pytest 两组 60 和 49 项另加 7 个子测试通过。使用合成数据执行客户端校验，客户端未单独部署。

按 scripts/deploy_taiko.sh 先发布推荐 0.47.2，再修正离线批量分析默认目录并发布 0.47.3，后者解包摘要 `c35bc6d33b68399b459f95bb40aca9a93954fd171e88c3b1e5bd135b110f3692`。已核验 Bot、Worker、Sync、Timer 的运行挂载，Makina 同步重新连接本地只读服务。Viewer 1.28.30、PG 与网关保持原位。18:34:44 停止上一版进程时有一次预生成 CalculationError，无法确认该次后台任务是否重试，最终版本未再见此错误。没有对真实账号执行补算。推荐回退可用 dcadfcf 的发布清单重发已保留的 0.47.1-530eb0abc5，不回退 PG。旧版离线命令不能继续用默认旧路径，需显式指定正式源或保留此版离线工具。

## 2026-12-16 存储专项补记

### 可用空间和释放量

上海时间，按两块盘各自的 `df -B1` 可用字节计算。前一次回收的 40.61 GiB 已包含在本次起值里。

|时点|系统盘 /dev/vda1 可用 B|数据盘 /dev/vdb 可用 B|
|---|---:|---:|
|15:03:58 开始|57,869,357,056（53.895 GiB）|31,859,265,536（29.671 GiB）|
|15:12:29 自动轮换后|61,061,984,256（56.868 GiB）|31,859,007,488（29.671 GiB）|
|15:17:00 隔离前|61,027,954,688（56.837 GiB）|31,858,294,784（29.670 GiB）|
|15:18:43 缓存退役后|71,648,968,704（66.728 GiB）|31,858,294,784（29.670 GiB）|
|15:18:48 收工|71,626,321,920（66.707 GiB）|31,858,294,784（29.670 GiB）|
|净变化|+13,756,964,864（+12.812 GiB）|-970,752（-0.000904 GiB）|

- 实际清理仅旧 ESE 的 2,937 个冗余 Git LFS 缓存对象。对象目录从 10,648,297,472 B 降至 22,765,568 B，释放 10,625,531,904 B（9.90 GiB）。隔离前至退役后的系统盘可用量增加 10,621,014,016 B。
- 15:06:49 至 15:12:14 原定备份任务自动轮换，恢复验证通过后清退旧链。起止归档 WAL 3,238,760,448 → 67,133,440 B，基备目录 2,122,891,264 → 2,137,358,336 B。两项合计自然释放 3,157,159,936 B（2.94 GiB）。未手动触发轮换，保留 15 分钟检查、3 GiB 或 24 小时轮换和现有告警线。
- Nginx 主实例的 http 级 proxy.conf 定义 cache_one，Viewer、Sakura 主站、upload、pjsk 的部分代理路径共用。保持 max_size=5g、inactive=1d、keys_zone=cache_one:20m。原二进制和配置参数 -t 通过，未重载、未清空，主动释放 0 B。目录 4,707,266,560 → 4,712,955,904 B，自然变化对可用空间贡献 -5,689,344 B。
- 系统盘剩余净变化 -20,037,632 B，包括同期业务、日志、文件系统及核查记录，缺少逐写入归因，全部列为未细分差额。数据盘无清理。对照用户给出的 78.69 GiB，终值仍低 11.98 GiB。正式曲库 9.99 GiB、保留实验材料 3.85 GiB、生产基备及 WAL、共享缓存仍占空间。历史起点未留同口径逐项清单，现存占用不能全部算作新增。

### 曲库去重与恢复

- 正式曲库 `/opt/taiko-da2/runtime/charts` 解析到 `/opt/taiko-da2/final-1214/charts`，同一设备、同一 inode。整目录 9.99 GiB，只计一次。Viewer 只读挂载下的 ESE 与 OurTaiko 样本已核对文件身份。增量仓库 `/var/lib/taiko-da2-ese/git` 保留，Git 对象 516,096 B，LFS 76,259,328 B。已发布 revision 和 retained 目录保留。
- 执行附件只读脚本，旧 ESE 的 5,931 个资源和旧 OurTaiko 的 26 个资源与正式内容相同，共 10,698,924,032 B（9.9641 GiB），均为单链接。另有 7 个 OurTaiko 独有 TJA（73,728 B）。这两个旧曲库仍有实际读者，工作区直接可回收量和实际释放量均为 0 B。
- 仍在运行的 `taiko-da2-makina` 只读挂载旧 ESE、OurTaiko 到 `/sources/ese`、`/sources/ourtaiko`，用空目录单独覆盖 `.git`，谱面索引也跳过该目录。旧目录还用于离线定数、合并索引、谱面修复、音频同步、研究和初次发布工具。部署、systemd、cron、其他项目、Git 引用及进程检查没有发现对旧 LFS 对象目录的独立使用。DA2 日更使用独立仓库和正式曲库。
- `/home/sigaer/git/ESE_autosync` 保留整个稀疏工作区。master 与本地 origin/master 均为 `8b1384c6c08806bbca0d2e887fe13fc813a7204c`，本地分支没有领先提交，未发现其他工作树、stash、未提交、未跟踪或忽略项。另有本地回退引用 `cb01aa31`，完整保留 Git 对象 10,700,947,456 B。工作区 2,938 条已展开指针对应 2,937 个 OID。只筛选 Git 指针、缓存实体和工作区文件大小及 SHA-256 一致、正式曲库另有同内容、缓存单链接且未被使用的项。保留 2 个无对应工作区原件的 LFS 对象、目录和访问权限，合计 22,765,568 B。
- 缓存先同卷隔离，验证通过才退役。没有改动受控文件、链接、索引、分支或媒体格式。用临时独立 LFS 存储离线重建一首 1,443,167 B 的音频，指针、长度与 SHA-256 全部吻合。主机受限目录 `/root/da2-space-1216` 留存映射、权限、原路径和验证数据。需要复原缓存时，在该目录执行 `python3 -B archived.py restore`，从原工作区或匹配的正式文件校验后逐项调用 Git LFS clean，已存在对象只校验。全量复原需预留约 10 GiB。

### 实验库及迁移副本

- `/var/tmp/da2-score-1214` 2.64 GiB，实例 7719001375762850147，端口 54842。五批原始记录合计 83,910 条，前轮逐条校验无摘要错误。保留 301,930 条观察、删除记录及封存输入。另有早期曲库输入约 41 MiB 保留。
- `/var/tmp/da2-window-lab.C931zmi6` 1.21 GiB，实例 7719055934979178988，端口 54937。两实例均正常关停，无活动监听、外置表空间或生产恢复引用，生产实例为 7719078179474263129。核对既有 `DA2-Storage-20261214` 清单及哈希、批次和本机封存文件。推荐导出 6,230 / 6,428 行，按摘要交集为 6,228 行，成长账本 17,853 / 18,756 行，交集 17,852 行。旧 snapshot2、窗口 final、delivery-only 分别有 205、227、6 份 SQLite，复核各批原始封存算法均通过。后两批分别与前面批次重合 517,865,472 和 8,470,528 个逻辑字节。删减成员会破坏批次封存校验，wave3_growth 仍按完整 final 的固定摘要回放。 当前基备无法重建历史水位和回执，两个目录分别释放 0 B。未启动实验库、另建恢复副本或修改库内文件。

### 功能验证

- 隔离前后以本机 HTTPS 访问 Viewer。首页、曲库、图片、曲目及 ZIP 下载均为 200。ESE 463、OurTaiko 1500 两首曲目的 TJA、WAVE 音频及解码 PCM 的 SHA-256 前后一致，ZIP 内容与挂载原件逐字节一致。魔王难度解析分别为 1,262 和 728 音符，PG 主定数分别为 15.382243 和 7.306911。使用支持 WebGL 2 的 Chromium 138 逐首打开练习页，下载并点击开始，播放器进入播放状态。未做人工听音。年度公开 OGG 请求 bytes=1024-2047 前后都返回 200 全量 4,328,614 B，未验证到 206，单列后续处理。
- 当天 09:42 独立核对 ESE 抓取与安装进程成功退出，记录 `9fcc8cb26dc13f01254935aa510cb469c97c0f5d installed 0 retained local 0`。使用已安装更新器的 tree 和 asset 只读核查，裸仓 HEAD 与已发布 revision 一致，5,935 个目标全部存在且非空。未触发额外日更或外部分发。
- Viewer 主站既有访问日志在隔离前后各取 98 秒（15:15:12 和 15:17:10 开始），分别 16 和 105 请求，均无 5xx。后段包含本次探测，流量不可直接比较。该日志未记录缓存命中、回源量和响应耗时，无法量化对应指标。Bot、Viewer、Makina、PG、同步、工作进程及日更和备份定时器均正常。

## 2026-12-16 收尾记录

### Hiroba 成绩保护

- 在 `migration/da2-postgresql` 上提交 `67904f2b625fe9a36553b24ef27808947b1c24fb`，发布清单为 `71e6d516a49496030981a4bedef03236ae743cc5`。个人登录、公开读取和本人验证后改用独立公开会话都在提交前检查八个分类、响应目标、详情结构、显式分数和曲号难度集合。单项最多尝试三次。失败时释放冷却，首次提示未写入，已有成绩提示保留。合法零分及有完整未游玩列表的空账号可提交。未改其他来源的保存和删除规则。
- 隔离 PostgreSQL 16.16 使用合成数据和模拟上游。定向测试 32 项通过。原有 631 谱，分别注入连续超时、解析无结果、异常 HTML 和列表缺页，逐谱内容、提交头、历史清单、提交数、回执数、成绩及成长事件数、删除计数保持一致。首次失败未建立成绩头。单谱短暂失败后恢复、首次成功、合法空账号、提分与重复请求均按预期。验证覆盖实际保存和事件边界，未启动外部奖励投递。
- 14:10 避开在途同步，用迁移工作树的 `scripts/deploy_taiko.sh 0.47.1 0` 发布 Bot 制品和共用该制品的服务。运行挂载和包摘要已核对，当前 `0.47.1-eea623d600`，Viewer 保持 `1.28.30-pg-cc3354e116`。没有重试事故账号、重置凭据或主动发消息。回退时从 `223bc07` 取出发布清单，按相同脚本重新发布已核验的 `0.47.1-9411357ab5`，不回退数据库。旧包存在本次修复前的风险。
- 只读核查从 12 月 14 日切换至本次部署前的 4 份不同 Hiroba 历史快照。12 月 16 日 12:30 的一份有 5 条移除，未找到同时段详情请求失败日志。旧解析为空可能无日志，不能归因为误删或排除漏抓。仅登记，未修改历史。

### 磁盘对账

按 `df -B1` 的可用字节除以 2³⁰。下表统计至清理结束。开始为 14:01，清理前为 14:11，清理后为 14:25。14:35 终值见收工复查。释放量按文件实际分配块、外部硬链接和实验目录前后差计算。12 月 14 日已回收的 17.25 GiB 未再计入。

| 分区 | 最早可比基线 | 本轮开始 | 清理前 | 清理后 | 清理窗口净增 | 至 14:25 净增 |
|---|---|---:|---:|---:|---:|---:|
| 根卷 /dev/vda1 | 12 月 14 日 09:11–09:25 约 54 GiB | 13.40 | 13.27 | 54.03 | 40.76 | 40.63 |
| 数据卷 /dev/vdb | 12 月 14 日 16:22 约 35.76 GiB | 29.68 | 29.68 | 29.68 | 0 | −8 KiB |

- 根卷从 14,390,624,256 增至 58,018,840,576 字节。按目录核算共减少 43,912,052,736 字节（40.90 GiB），其中含本轮新建再清理的构建目录与安装缓存。至 14:25 净增 43,628,216,320 字节。相差约 0.26 GiB，包括发布制品、校时安装、保留输入、期间 WAL 和其他在线写入，无法逐字节归属。
- 旧成绩和窗口实验区回收 21.08 GiB。核对独立实例标识、隔离网络、原料外键和 83,910 条原始载荷 SHA-256 后，在旧成绩实验库中退役可重建的 `score.chart_score` 和 `score.field_value` 派生行，空表加 `evicted_` 前缀防止误读。需要复用时按对应导入版本从原始载荷重建并核验。两个已停实验实例的预分配段由 PostgreSQL 自行回收。未手删生产数据文件或归档段。
- 退役整套隔离验收、权限、模拟恢复、首批实验与临时 PG 工作区 4.86 GiB，旧发布和过期阶段制品 6.06 GiB，构建目录 5.47 GiB，按 Git 对象核对的源码副本和编译产物 2.46 GiB，缓存及解包目录 0.93 GiB，旧 wheel 0.04 GiB。另清理内存盘 /tmp 约 1.65 GiB，未计入两盘。保留 DA2 两个工作树、其他项目工作树和未匹配的源码。已删除但进程仍占用的根卷文件约 0.36 GiB，主要属于早于施工的浏览器和编辑器进程，未中断。数据卷此项为零。
- 根卷旧实验区 `/var/tmp/da2-score-1214` 余 2.64 GiB，`/var/tmp/da2-window-lab.C931zmi6` 余 1.21 GiB，含不同水位原件、快照、回执与迁移证据。首批曲库输入留存约 41 MiB。生产 `/opt/taiko-da2/final-1214/charts` 仍被运行路径引用，占 9.99 GiB。旧运行树、正式业务数据及有效回退链保留。清理明细和检查记录存放在主机受限目录 `/root/da2-close-1216`。
- 数据卷本轮从 31,867,891,712 变为 31,867,883,520 字节，未删除文件。与旧基线相比减少约 6.08 GiB，现有正式 PG 占 5.95 GiB，余约 0.14 GiB 无法按旧快照细分。另有 bottle 52.61 GiB、sekaiFlac 23.67 GiB，均属其他业务。`/root/data/disk` 和 `/data/disk` 是同一卷。
- 最早根卷实测来自 `/mnt/data/DA2-ADR-001/PERFORMANCE_BASELINE.md`，数据卷来自 [存储记录](STORAGE_FOOTPRINT.md)。既有文档中的约 70 GB 为口述估算。未找到能证明根卷单独剩 80G 的记录，也无法确认是否合计两盘。如按 80 GB 十进制理解，和清后相差约 20.47 GiB。该差额在首份约 54 GiB 的快照中已基本存在，不能算作本轮遗留。两盘清后合计约 83.71 GiB，不能相互替代。
- 清后旧基备约 1.98 GiB，归档 WAL 约 2.9 GiB，已计入占用。按下一份基备上限 8 GiB、最近一次恢复实测 5.87 GiB、WAL 增长到 6 GiB 上限另需约 3.1 GiB、根卷告警线 10 GiB 计算，仍有约 27 GiB 余量。数据卷空闲约 25.17%，高于 20% 告警线约 6.1 GiB。保留自动轮换及恢复验证，未修改告警线、保留期或创建整库验证副本。

### 主机时间

主机原来没有运行校时服务。安装日志显示 2025-08-07 移除了 chrony，systemd-timesyncd 被屏蔽。14:14 直接查询五个腾讯云内网源及腾讯、阿里、Cloudflare 外部源，实测系统慢 50.568–50.572 秒。恢复 chrony 4.6.1，因系统 Perl 版本采用兼容的 adduser 3.134，包来自签名验证过的 Debian 索引。保留 Asia/Shanghai 和原五个内网源，至少两个可用源才校正。移除启动跳时规则，启用平滑校正与开机自动启动。未手动拨钟、重启服务器或改写业务时间戳。14:16 开始校正，14:19 慢约 42 秒，14:25 独立测量慢约 26.39 秒。

14:34:34 已收敛。14:35:17 复查 chrony 已启用并随系统启动，内核 `NTPSynchronized=yes`，`Leap status Normal`。主源为 `time5.tencentyun.com`（169.254.0.83），其余四源参与合并，五源可达记录均为 377。主机较 NTP 快约 0.11 毫秒，独立 UDP 查询腾讯及阿里外部源的偏差绝对值分别约 0.09、0.50 毫秒。Cloudflare 末次未应答，未配置为运行源。收敛后将已同步的系统时间写回 UTC 硬件时钟，未从硬件反向设置系统时钟。

### 收工复查

14:35 Bot、Viewer、Worker、Sync、Timer、PG 与公开服务均正常。监测、HTTPS、练习、曲库和备份最近执行结果成功，归档失败和待处理成绩事件均为零。两种消息通道均已有自然收发，尚未观察到发布后新的 Hiroba 同步。没有为观察真实流量延长任务。校时期间两盘继续写入，14:35 最终根卷余 57,992,355,840 字节（54.01 GiB），相对本轮开始净增 43,601,731,584 字节（40.61 GiB）。数据卷余 31,861,223,424 字节（29.67 GiB），净减 6.36 MiB。以下原验收条目保留历史口径。

## 2026-12-15 原验收条目

上海时间 2026-12-15。唯一验收表。每行按实际功能锁定，只有该行发现新缺陷才重开。历史报告仅作证据，优先采用最近一次覆盖同一行为的实测。生产批次为 `f7871147-2b02-4316-a7df-3dd104669a0f`。

W1 指 /mnt/data/DA2-Wave1/status.md，W2 指 [导入与回放](../../docs/da2-status.md)，W3 指 [生产投影](WAVE3_RUNTIME.md)，W4 指 [隔离写入](WAVE4_WRITES.md)，W5 指 [站点](WAVE5_VIEWER.md)、[调度](WAVE5_WRITERS.md) 和 [恢复](WAVE5_RECOVERY.md)。B、V 分别指 taiko-bot 和 taiko-forum/taiko_viewer 的迁移分支。B 的 final_ 与 production/ 相对 maintenance/da2。PG 表均取固定运行批次。各行的 PASS 只覆盖列明的功能和环境。下表 Bot、Viewer、Worker、Timer、Sync 对应 taiko-da2@ 实例，完整名称见运行手册。日志在随附证据包中。

|业务域|实际功能|代码入口|生产服务|数据来源|当前实现|缺失工作|测试证据|最终状态|
|---|---|---|---|---|---|---|---|---|
|基础|并发、角色和批次限制|B da2/ops/access.py|taiko-da2-pg|PG da2_endpoint|五身份 Unix socket、SCRAM、RLS|无|W1 故障演练、W2 72 连接、W3 160 条策略|PASS|
|灾备|同机恢复|B da2/ops/restore_probe.py|taiko-da2-backup.timer|PG 基备、WAL|封存点恢复到独立目录|无|W5 19:19 的 236 表摘要相同，2298 分区|PASS|
|灾备|整机损坏|B da2/ops/local_backup.py|taiko-da2-backup.timer|本机盘|单机风险已接受|无异机副本|W5 恢复记录|EXCEPTION ACCEPTED|
|成绩|当前成绩与历史回放|B production/recover_history.py、da2/score_history.py、taiko_store/reader.py|Bot、Viewer 读服务|PG score.history_snapshot、history_recovery、当前成绩|固定 1499 个来源，1283 个标记全量、208 个旧式全量。1491 个重放与原当前逐谱面相等，含 577 个旧链异常|无，原件与可展示数量分列|DA2-HISTORY-EVIDENCE.zip 中 per-source.csv、final.log、batch.log|PASS|
|成绩|历史缺口隔离|B production/history.sql|Bot、Viewer 读服务|PG score.history_recovery|8 个仅当前，1 份未来增量单列。2 个标识不可寻址且无绑定，未并入账号|缺少原始基线或确认身份，维持隔离|state.log、per-source.csv|EXCEPTION ACCEPTED|
|成绩|历史页面数据、变化与趋势|B taiko_store/bridge.py、V growth-history/service.ts、B center/b30_history.py|Viewer 1.28.4、Bot 0.47.1|PG score、catalog、product|1489 个有历史的来源完成应用读回。5 个绑定样本读取正式 Viewer 服务，含新旧混合与 1307 份快照。隔离 OneBot 返回走势和成绩图片|无，Viewer 测试到历史服务层|viewer.log、history-commands.log、dedup.log、ratings.log|PASS|
|成绩|Viewer 个人趋势、最佳成绩、推荐和词云出图|V services/account/charts.ts、B da2/ops/viewer_charts.py|Viewer、compute.socket|PG score、catalog|现行绑定前后核验，只读计算。V1 Top20 90 日趋势与 Bot 解码后逐像素一致|无，限正式制品计算和浏览器隔离回放|DA2-DISPLAY-1215.log，4 项出图，趋势和 B20 浏览器回放|PASS|
|成绩|本人登录后在公网生成趋势图并查看|V pages/tools/trend.vue|Viewer|PG identity、score|未登录 API 返回 401，未使用本人凭据|真实用户会话生成及收图待验证|DA2-DISPLAY-1215.log|NOT STARTED|
|展示|小咚曲目成就、评级与总游玩数|B center/display_support/draw_dress.py、metric.py|Bot 0.47.1|PG score、catalog|五个难度的成就和当前面板评级按在架谱面计算，总游玩数保留原口径|无，限九个来源与隔离双端回复|DA2-MYDON-1215.log，216 项数值一致，另有两项回归测试|PASS|
|运行|正式 Bot 的系统账号和数据库角色|B production/bot-business.conf、launch.py、da2/ops/resident.py|taiko-da2@bot|systemd、PG|UID 0，数据库登录 taiko_bot，各业务域独立角色|无|DA2-MYDON-1215.log，实际进程与 PG 会话|PASS|
|展示|小咚称号和个人布局|B center/display_settings.py、display_host_support|Bot|PG catalog.mydon_showcase、taiko_custom_titles|读取正式称号与展示设置|无，限已测样本|DA2-DISPLAY-1215.log，143 条与 5 个槽位，隔离命令出图|PASS|
|展示|个人页我的小咚图片与候选|V server/utils/account/my-don.ts、B da2/ops/viewer_charts.py|Viewer 1.28.7、compute|PG identity、score、catalog|四账号三布局并发读取，两个账号核对 48 项绘制值、85 项自定义称号|未核对浏览器登录态|[生产核对](VIEWER_MYDON_1215.md)|服务通过|
|展示|个人页称号保存|V server/infrastructure/da2/my-don.ts|Viewer 1.28.7|PG identity|同一事务更新布局与有序称号|只做事务回滚测试|[生产核对](VIEWER_MYDON_1215.md)|事务内通过|
|查询|歌曲排行真实上游结果|B center/query_cluster.py|Bot|PG catalog、score，Wahlap|地区、曲目读取及隔离期间提示已验证|待验证真实上游榜单及发送|DA2-DISPLAY-1215.log，仅内部|NOT STARTED|
|成绩|真实更新后继续保存和去重|B da2/runtime_score.py、production/history_cursor.sql|Bot、Worker|PG score.business_revision、score.observation|原进度继续递增，既有 3 份同源备份只计一次，首次续写 44 变 45|无|after-update.log、rollback.log、state.log|PASS|
|练习|历史目标、余额和推荐候选|B makina/continuous_settlement.py、portfolio/service.py、production/practice.py|Bot、Worker、practice.timer|PG growth、portfolio、score|179 条区间或游玩证据、6 条仅确认达标。8 个有奖励的来源余额相符。实算 1194 个候选|2 个多绑定游标按原规则隔离|practice.log、standing.log、business.log、sync.log|PASS|
|同步|保存、去重、回执|B da2/events.py、V server/infrastructure/da2/sync.ts|Sync、Viewer|PG score、product|独立库提交与生产回滚|无|W3 历史 403 条及冲突，W4 重启单回执|PASS|
|推荐|计算和本地确认|B taiko_bot/portfolio、da2/growth_receipts.py|Bot、Worker|PG portfolio|115 分片，204 份投递关联|无|W3 真实 24 候选、W4 重试仅一回执|PASS|
|练习|观察及检查点|B da2/shards.py|Sync、Worker|PG score|111 分片，隔离一份缺来源分片|无|W3 4888 张谱面、W4 12 检查点|PASS|
|Makina|跨周奖励、购买及幂等|B da2/growth_ledger.py|Bot、Timer|PG growth|32 表 18755 行|无|W4 首结 4、重试 0、购买仅扣一次|PASS|
|消息|内部中断恢复|B da2/ops/publication_pump.py|Worker、Timer|PG outbox、inbox|按操作号和摘要交接|无|W4 exit 75、W5 两项自动消费|PASS|
|身份|会话、撤销、重启|V server/infrastructure/da2/identity.ts|Viewer|PG identity|导入 861 账户与 790 绑定。新增 3 个无绑定测试账号均已禁用|无|W4 绑定证明、session-final.log、pg.log 撤销 3 有效 0|PASS|
|身份|跨端身份归属|V scripts/da2_identity|Viewer、Bot|隔离记录|587 个未确认身份不合并，不据此授权|继续隔离|W1、W2 身份差异|EXCEPTION ACCEPTED|
|社区|发帖、反馈、UGC 和审核仓储|V server/infrastructure/da2/community-write.ts|Viewer|PG community、ugc|按请求号去重、审核校验|无|W3 343 主题、W4 权限拒绝及隐藏重放|PASS|
|统计|Rating、曲库计算|B da2/compute.py、V server/infrastructure/da2/rating.ts|Worker、Viewer|PG compute、catalog|4 份输入及 13 参数|无|W2 6164 项复算、W3 4784 索引|PASS|
|曲库|生产目录与工单最小读权限|B maintenance/da2/final_catalog.py|Viewer、PG|冻结公开输入投影到 PG|原 8 项补齐至 19 项，另补 2026 段位，核验摘要及三处权限|无|catalog.log、dani-import.log 20/20|PASS|
|Miku|/uploadTaikoLogin 续期|Sakura_bot miku_bot/sekai/upload/taiko_login.py、B production/login.py|sekai-upload、taiko-da2-login.socket|PG score.wahlap_credential|只处理原有登录凭据。验证账号和有效期，密文按版本追加，旧 JSON 写入器已移除|未主动替换有效生产凭据|8580d221，10 项测试，原凭据本机幂等 200，无效公网 400，其他游戏 OPTIONS 200|PASS|
|年度|虹2025 下线|V server/middleware、server/plugins/annual-summary.ts|Viewer|关闭|不启动生成器|无|W5 五个路径 410|PASS|
|同步|当前本人国服成绩拉取与提交|B update_user.py、native_wahlap_update.py、da2/wahlap.py|Bot|PG principal、score 与 Wahlap|上游四请求、身份复核、历史基线及新成绩原子写入|无|recovery.log，201、201、200、200，重试后独立读回，两个事件均已交接|PASS|
|绑定|当前国服绑定对应当前成绩|B da2/runtime_score_binding.py|Bot|PG principal.bind、score.source|2409 条中 2395 条匹配，涉及 1718 个不同鼓众 ID|14 个 ID 各缺 1 条当前成绩，13 个未见旧清单，1 个仍保留隔离|23:44 正式批次绑定复查，recommendation.log|FAIL|
|消息|正式 QQ 接收、匹配、回复|B taiko_bot/bootstrap.py、runtime/message_channels.py、center/update_cluster.py|Bot|官方 WebSocket、PG control|正式凭据由 systemd 装载，按原规则回复|无|production.log，22:43:37 实收更新指令，22:43:38 返回发送成功，另有推荐、Makina 响应|PASS|
|消息|OneBot 反向连接及路由|B onebot_runtime/adapter.py、da2/control_routing.py、production/taiko-onebot.conf|Nginx、Bot|原有客户端、PG control|37564 反向 WS，仅原连接来源与账号组合，PG 路由共用会话|本次启动记录 16 次连接，未据此认定所有客户端均在线|production.log 真实接入和来信，isolated.log 21 个连接、匹配、发送及应答|PASS|
|消息|OneBot 正式会话 taikoupdate 的回复回执|B center/update_cluster.py|Bot|正式 OneBot|正式来信命中 update_cluster 并返回发送回执|无，限发送回执|23:42:14 至 23:42:48，recommendation.log|PASS|
|消息|正式 QQ 完整更新后自动回复|B center/update_cluster.py、native_wahlap_update.py|Bot|PG score、Wahlap|23:33:13 实收并匹配，四次上游请求成功，23:33:50 发送成功。PG 独立读回 1269 条当前成绩、45 份历史|无，发送回执不代表用户已读|messages.log、after-update.log、state.log|PASS|
|消息|查分、Rating、推荐和图片|B player/entry.py、b30.py、recommendation.py、public/catalog_provider.py|Bot|PG score、catalog、portfolio|已验证未绑定提示、公开可见账号查分和 Rating 图片、QQ 图片链接|无，限所列用例|isolated.log，正式 QQ 推荐回执见 production.log，修正字体读取后双端隔离收图见 recommendation.log|PASS|
|开放|正式流量切换|B production/publish.py、taiko-da2-www.socket|Nginx、Viewer|正式 PG 制品|公网 HTTPS、旧论坛有效证书及 301，独立 Unix socket|无|21:21:30 https.log、修复后 verify.log、cn.log、formal.log|PASS|
|保留|清理历史|B maintenance/da2/production/freeze.py|taiko-da2-freeze|旧库与文件|维持封存|迁移确认及独立授权|fence.log 七处只读|NOT AUTHORIZED|
|客户端|公开目录、资源清单和下载|V server/infrastructure/da2/publication-catalog.ts|Viewer|PG catalog、已发布 ZIP|沿用原协议，仅挂载只读资源|无，未做整包带宽测试|W5 16 份下载摘要全匹配、probe.log 200|PASS|
|页面|登录、会话、公开页及论坛|V server/infrastructure/da2/identity.ts、community.ts|Viewer|PG identity、community|HTTPS 实际登录、个人页和工单列表、重启保持、退出后重放拒绝|无|W5 浏览器、session-final.log、verify.log|PASS|
|客服|工单创建、详情、回复、关闭|V server/infrastructure/da2/tickets.ts|Viewer|PG community、identity|隔离库验证跨用户拒绝、去重和客服权限|无|social.log|PASS|
|社区|关注、拉黑、解除|V server/infrastructure/da2/relationships.ts|Viewer|PG community|双向事务互斥，拉黑清理关注|无|social.log|PASS|
|开发者|注册、授权、证明和撤销|V server/infrastructure/da2/grants.ts|Viewer|PG product、identity|已批准应用和已验证绑定，隔离库验证|无|grants.log|PASS|
|开发者|授权管理页面|V pages/account/developer、server/services/developer-api-v1|Viewer|功能开关|开关关闭时页面按约定返回 404|未验证开关开启下的浏览器流程|W5 grants 404、grants.vue 第 8 行、common.ts enabled|NOT STARTED|
|身份|OIDC 单次同意、授权与会话撤销|V server/infrastructure/da2/oidc.ts|Viewer|PG identity|错码拒绝、消费一次、会话撤销后授权失效|无|auth.log 隔离库|PASS|
|后台|审核与管理员操作记录|V server/infrastructure/da2/admin.ts、community-write.ts|Viewer|PG admin、community、ugc|审核仓储和管理审计记录分开验证|无|W4、auth.log 隔离库|PASS|
|后台|管理登录后的整页操作|V server/utils/admin、server/infrastructure/da2|Viewer|管理认证 API、正式 PG 和原资源|登录、工作台、活跃、UGC、题库、封面、称号及别名读取已核对|全部写入及管理员浏览器逐页复核未完成|[生产验收](VIEWER_ADMIN_1215.md)|PARTIAL|
|成绩|当前绑定歌曲列表与单曲|V server/infrastructure/catalog-identity.ts、server/utils/account/songs.ts|Viewer、read.socket|PG catalog、score、identity|统一 16 MiB 读取限制，修复旧池调用|无|compiled-final.log song|PASS|
|成绩|锁定和解锁谱面|V server/infrastructure/da2/song-locks.ts、B production/song_locks.sql|Viewer|PG score、identity|校验当前绑定、撤销、原生排他锁|无|lock.log 合成身份并发及越权测试|PASS|
|成绩|人工创建、修改、历史回滚与生命周期|V server/services/account/manual-creation.ts、B production/publish.py|Viewer、read.socket|PG 既有记录|关闭编辑和人工账号管理，保留查询、锁定|写入及历史回滚未迁完|原 queues.log、verify.log 五个 POST 403|FAIL|
|曲库|定数表首页、难度筛选和搜索|V server/infrastructure/da2/constants.ts、Table.vue|Viewer 1.28.6|PG catalog.v2_chart、item、dataset|同一正式批次关联歌曲，缺行或无在架谱面报错。完整发布不再显示家用机回退提示|无|12 月 15 日公网 62 页与库内原始 CSV 逐字段一致，6164 张谱面含在架 2510 张。1440 和 390 像素下筛选松 2914、表 2854、里 396，搜索 NAKED GLOW 表谱 823 音符、主定数 7.26。清除 8 份旧接口缓存后复测通过|PASS|
|进度|星级、段位、命名列表、定数图|B da2/ops/compute_worker.py、V server/services/account/progress.ts|Viewer、compute.socket|PG score、catalog，图片素材只读|2026 先核实段位存在再渲染，编号也从 PG 取|无|compiled.log progress、progress-more.log named/constant、dani.log 初段|PASS|
|个性化|普通推荐、成长和数值 Rating|V server/services/account/python-compute.ts、B da2/ops/compute_worker.py|Viewer、compute.socket|PG score、catalog|已绑定身份，Viewer 和计算进程分离|无|computation.log growth/ordinary、compiled.log rating|PASS|
|个性化|推荐组合和可见卡片详情|V server/services/recommendation-portfolio/provider.ts、B taiko_bot/portfolio/viewer_read.py|Viewer、compute.socket|PG portfolio、score|本地套接字校验对端，核对发布序号和指纹|无|portfolio2.log、compiled.log portfolio|PASS|
|随机 Rating|个人计算和分布读取|V server/infrastructure/da2/random-v2.ts、v2RandomRating.ts|Viewer|PG catalog.random_v2、score|按歌曲 ID 与难度匹配，模型和汇总文件仍做完整性校验|无|compiled.log、mapping.log|PASS|
|随机 Rating|旧结果复用及新增补算|V server/services/content/randomV2Catalog.ts、B production/random_increment.py|Viewer、catalog.service|PG v2_chart、random_v2_increment|复用 6156，补算 4，合格 6115，质量排除 45，另 4 跳过|无|increment.log、increment-skip.log、public.log|PASS|
|练习包|可确认的谱面和音频发布|B final_assets.py、final_media.py|Viewer|PG 曲目路径，ESE、OurTaiko 媒体|2990 条引用有配对，5918 个去重文件，所有音频文件头已查|无|assets-final.log、probe.log、media.log 五份 ZIP 解包|PASS|
|练习包|其余 6 条曲目引用|B final_assets.py、V songTjaBundle.ts|Viewer|PG catalog|1397、1543、1544、101622 无路径，101620、101621 缺可确认原件，分别隐藏下载|仍缺六份可靠资源|原 media-gaps.log、public.log 逐首 404|FAIL|
|OurTaiko|官方全量及分页接口、快照入库|B taiko_bot/offline/ourtaiko_catalog.py、da2/ourtaiko.py|Worker|正式 API 格式、PG catalog.ourtaiko_input|校验覆盖和唯一 ID，冻结快照 2993 条，禁旧缓存刷新|无，限离线契约和导入|ourtaiko.log、api-input.log、api-catalog.log|PASS|
|曲库作业|09:42 正式 API 更新与新增曲目发布|B production/catalog_refresh.py、catalog_refresh.sql|catalog.timer、Worker|PG catalog|单独抓取、校验、新 ID 追加、保留原版，失败回滚|本次无真实新增，发布分支用事务回滚验证|ourtaiko.log、rollback.log、status.log|PASS|
|群聊插件|群开关和分日计数|B da2/groupmate.py、production/build-groupmate.py|Bot|PG control.groupmate_state|固定依赖摘要，按上海日期读取，保留原记录|无|group-import.log 4/12/18、group-state.log、startup.log|PASS|
|调度|内部消息轮询与进程驻留|B da2/ops/resident.py、publication_pump.py|Worker、Timer|PG control、score、portfolio|Worker 每秒观察，Timer 当前每 30 秒交接|无|W5 两条自动交接、residents.log、health.log|PASS|
|同步|查未决采集、拒绝未授权新请求|B da2/ops/resident.py、V server/infrastructure/da2/sync.ts|Sync、Viewer|PG score、product|只核查，不自动重发|无|residents.log、queues.log 均 0|PASS|
|后台|Viewer 流量采集|V server/plugins/viewer-traffic.ts、server/infrastructure/da2/traffic.ts|Viewer|本站日志输入、PG admin|从原游标续读，分钟桶和游标原子提交，保留历史|无|traffic.log 回滚及去重、traffic-before.log 和 traffic-after.log 积压归零|PASS|
|隔离|运行进程禁旧文件、SQLite、MySQL|B production/guard.mjs、legacy_guard.py、install-fence.py|五实例、两 socket、旧服务|PG、只读媒体|15 个旧入口按已接收批次禁启，七处旧数据只读，共享 MySQL 保留|无，限已启动进程|health.log、fence.log、probe.log|PASS|
|隔离|线上业务禁用旧存储|B production/guard.mjs、legacy_guard.py、publish.py|五实例、Miku|PG、只读媒体|旧路径隔离，旧写入入口拒绝，人工操作关闭|人工写入和资源缺口按各自行处理|denied.log、frozen.log、verify.log、pg.log|PASS|
|构建|生产 wheel 与 Nuxt SSR|B pyproject.toml、V nuxt.config.ts|Bot、Viewer|固定依赖和生产配置|0.47.1、1.28.4，段位页按请求读取|无|build.log、wheel.sha256、view-final.sha256|PASS|
|冷启动|私网进程、套接字、停止和恢复|B final_runtime.py、production/taiko-da2-internal.target|五实例和两个 socket|PG、systemd 加密凭据|已启用私网目标，停止时回收登录权|无，未重启整机|stop5.log、runtime.log、enable.log、health.log|PASS|
|技术债|历史类型诊断|V tsconfig.json|Viewer|构建输出|293 降至 292，新增 0|余项单列，不阻断内部运行|type-final.log|EXCEPTION ACCEPTED|
|外部|邮件、实际 OIDC 回调和对外通知|V server/utils/support.ts、reverse-oidc|Viewer|PG 待发送、未对外连接|不宣称送达|真实发送与回调授权|tickets.ts 保留 pending，未启动对外适配器|NOT AUTHORIZED|
|公网|重启转发和连续监控|B production/taiko-da2-www.service、taiko-da2-https.timer|Nginx、systemd|公开域名 TLS|热修切换曾有一次 502，增加就绪等待|无|restart.log 修复后跨重启 16/16 为 200，status.log|PASS|
|社区|补登记已发布谱面和 UGC 查询|B production/ugc_registry.sql、V server/services/ugc/chart.ts|Worker、Viewer|PG catalog、ugc|保留旧 ID 和审核状态，新增 6461，重复写入 0|无|registry.log、verify.log，已下架谱面 410|PASS|
|推荐|常驻推荐预计算及个人组合|B taiko_bot/portfolio/monitor.py、production/bot-business.conf|Bot、compute.socket|PG portfolio、score|PG 通知与定时追赶，24 份池中上线后新增 1 份|无|pg.log、compute.log、compiled.log|PASS|
|练习|Practice 和 Makina 发布后核对|B production/practice.py|practice.timer|PG growth、principal、score|确认一个游标从 16 到 19，两个多绑定游标未自动处理|不推断身份或补发奖励|sync.log、W4 结算回放|PASS|
|曲库|已有维护字段替换和新媒体自动生成|B production/catalog_refresh.py|catalog.timer|PG catalog|只追加可确认曲目，保留原字段与资源|原始层 13 项差异未覆盖，新音频和谱面不自动发布|ourtaiko.log|NOT STARTED|
