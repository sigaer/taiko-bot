# taiko-bot

《太鼓达人》QQ Bot，支持 OneBot V11 和 QQ 官方机器人。曲库、素材和成绩通过 `https://viewer.sakura-bot.cn` 获取。

常用功能：歌曲与别名查询、查配置、查分、B30、推荐、进度与趋势、我的小咚、词云、机厅地图、猜歌，以及账号绑定、切换和成绩同步。

`推荐歌曲 v2 综合 [数量]` 按旧谱准确率 +0.5、+1、+2 个百分点，试算加权 Top20 综合 Rating 的净提升。
只输入 `推荐歌曲 v2` 默认推荐综合；也可显式选择综合、体力、手速、爆发、精度、节奏或复合。
每谱取最小能提分的档位，先小档位再按收益排序；默认 20 首，可选 1～50 首。
图片沿用其他维度的推荐表格，仅展示曲目信息、精度和推荐指数。规则及验证见 [V2 综合提分推荐](docs/recommendation-v2-overall.md)。

Center 的 MY MAKINA 提供双轨成长：`makina 履历` 查看已核实的成绩与皇冠收藏，
`makina 履历详情` 比较履历起点与当前记录，`makina 履历成就` 查看永久履历里程碑。
`makina 共同成长` 进入原有练习、等级、羁绊、成就和回忆。履历称号可在背包装备，
已有收藏不发放经验、羁绊、星砂或周成长。口径和阈值见 [R1.3 校准说明](docs/makina/r1.3-calibration.md)。
角色互动、共同回忆与成长规划见 [MY MAKINA 长期策划](docs/makina/long-term-design.md)。

**MY MAKINA · 0.54.7**　[玩家速查](docs/makina/r2-commands.md) · [运行和复核](docs/makina/0546-operations.md)

在 QQ 群聊或私聊发送 `makina`，从主页挑歌、看本周成长、试穿或读回信。练完点「更新并结算」，即可同步当前绑定账号并查看练习收获。只想核对已保存的成绩，打开「更多玩法 → 只结算已有成绩」。预览按商品名直达，核价、兑换、清单编辑和分享确认由 QQ 自动引用原卡。

**0.52.1 归档**　[修复与验收](reports/makina/release-0521.md)

**0.52.0 归档**　[总报告](reports/makina/r2-round3.md) · [Owner 审阅单](reports/makina/r2-round3-owner-review.md) · [离线回放](reports/makina/r2-round3-review.md) · [命令速查](docs/makina/r2-commands.md)

从上海时间 2026-12-28 零点起，只练自选曲也能成长。可信新练习可获得基础成长和回忆，额外目标奖励要求原始推荐送达与达成。详见[共同成长规则](docs/makina/r2-round3-contract.md)、[验收矩阵](reports/makina/r2-round3-matrix.md)与[发布手册](docs/makina/r2-round3-runbook.md)。数据库升级到增长域第 11 版后，需要使用核验过的保护回退程序。

**MY MAKINA 第二轮存档**　[开发交接与试玩](docs/makina/r2-round2-handoff.md) · [Owner 验收单](reports/makina/r2-round2-owner-review.md) · [总报告](reports/makina/r2-round2.md)

**MY MAKINA 第一轮存档**　[开发交接与独立复现](docs/makina/r2-handoff.md) · [Owner Review 验收单](reports/makina/r2-owner-review.md) · [38 组图文](reports/makina/r2-review/README.md) · [测试及性能对照](reports/makina/r2-round1.md)

### 机厅地图

城市、区县、店名和地址关键词均可用简体或繁体，例如 `廣州哪裡有鼓`、`上海浦東哪有鼓`、`深圳哪有鼓 萬達`。
发送 `香港哪有鼓`、`澳門哪裡有鼓`、`臺北哪有鼓`、`东京哪有鼓` 或 `London哪有鼓` 查店。
可加店名或地址关键词和页码，例如 `悉尼哪有鼓 KOKO`、`台中哪有鼓 2`。未找到本地城市时，可按国家查询并用当地拼写筛选。

大陆城市和区县继续使用鼓众地图。港澳台和海外采用 [ZIv](https://zenius-i-vanisher.com/v5.2/arcades.php)
的社区登记，由 [Arcade-Maps](https://github.com/JonathanLiu1401/Arcade-Maps) 汇总。
版本和台数仅在有对应记录时显示，日期为快照资料日期，出行前请向店铺确认。
中心 Bot 每天检查一次公开快照，失败时保留缓存。自部署端通过现有 Viewer 地图快照同步，无需配置 ZIv 账号。

## 1. 准备

- Python **3.11**、Git，Windows / Linux / macOS 均可。
- 已能登录的 OneBot V11 客户端，或 QQ 官方机器人应用凭据。
- 可访问 PyPI 和 `https://viewer.sakura-bot.cn`。
- 已获批的 **Developer token**，用于读取全部用户成绩及调用 Bot 绑定、同步接口；仍受每日额度限制。

常规部署无需自建 Viewer、MySQL 或 Redis 服务。

Viewer 支持在账号资料里直接验证 Hiroba 太鼓番。玩家按页面提示暂时修改公开昵称，由中心服务读取并核对。个人凭据、QQ 和开发者令牌不参与这项验证。验证完成后可以恢复昵称，选择公开同步或从浏览器导入成绩。

中心部署需要先运行 Viewer 仓库的 `scripts/da2-hiroba-binding.sql` 并保留现有公开资料读取服务。仅 Viewer 内部计算通道接受 `locale`（`zh`、`ja`）和 `region`（`cn`、`jp`、`asia`、`kr`）。地区决定曲库和图表，成绩归属仍由已验证的绑定决定。

Center 通过独立的 `taiko-viewer-bridge.service` 在 `127.0.0.1:37565` 提供 HTTPS 推荐读取。接口契约见 [R2.2 Viewer Bridge 交接说明](docs/recommendation-r22/viewer-bridge/README.md)。该接口使用独立服务间凭据，默认禁用，仅供 Viewer 后端通过 HTTPS 调用。

## 2. 安装

### Windows PowerShell

```powershell
git clone https://github.com/sigaer/taiko-bot.git
cd taiko-bot
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### Linux / macOS

```bash
git clone https://github.com/sigaer/taiko-bot.git
cd taiko-bot
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -r requirements.txt
cp .env.example .env
```

以下命令均在 `taiko-bot` 目录、已激活的虚拟环境内执行。

## 3. 配置

编辑 `.env`，填写自己的 Developer token：

```env
HOST=0.0.0.0
PORT=37564
TAIKO_SONG_PROFILE=client
TAIKO_VIEWER_BASE_URL=https://viewer.sakura-bot.cn
TAIKO_VIEWER_DEVELOPER_TOKEN=你的DeveloperToken
```

### OneBot V11

在 OneBot 客户端配置反向 WebSocket：

```text
ws://127.0.0.1:37564/onebot/v11/ws
```

如果 OneBot 与 Bot 不在同一台设备，把 `127.0.0.1` 改为 Bot 的可达地址，并放行配置的端口。

### QQ 官方机器人（可选）

在 `.env` 中增加：

```env
QQ_IS_SANDBOX=false
QQ_BOTS=[{"id":"你的AppID","token":"你的Token","secret":"你的Secret","use_websocket":true,"intent":{"c2c_group_at_messages":true,"at_messages":false}}]
```

测试应用可改为 `QQ_IS_SANDBOX=true`。接收事件需在 QQ 开放平台启用相应权限。

从 0.23.0 起，QQ 官方 Bot 的图片回复默认使用 Markdown HTTPS 图片，包括 `taikobxx`、六维/走势、个人信息、谱面和社区图片。需将本机 `storage/output/qq_markdown_cache/` 通过自己的 HTTPS 静态站点公开，并设置对应地址：

```env
QQ_MARKDOWN_IMAGE_BASE_URL=https://你的域名/qqbot-cache/taiko
```

图片、说明文字及快捷按钮放在同一条 Markdown 中，不附加引用。OneBot 继续使用原图片发送方式。
缓存使用随机文件名，默认源文件保留30分钟，每5分钟清理一次；收到 URL 的人可在有效期内访问图片，CDN/客户端缓存可能延长可见时间。
这也适用于真实玩家图片，请据此设置静态目录和缓存生命周期。可用 `QQ_MARKDOWN_IMAGE_TTL_SECONDS`、`QQ_MARKDOWN_IMAGE_CLEANUP_INTERVAL_SECONDS` 调整。
仅在本地缓存写入失败时沿用富媒体回退；接口超时或未知结果不会自动重新上传补发。

0.24.1 将官方 QQ 中心端「是什么歌」的可选路径简化为 Viewer 现有固定谱面 URL：
`https://viewer.sakura-bot.cn/api/content/songs/{id}/chart-image?difficulty={1..5}`。
设置 `TAIKO_QQ_FIXED_FUMEN_URL=1` 启用，默认关闭；无需 Manifest、额外资源发布或续期任务。
仅检查本机谱面头部尺寸，缺失或不可读时在发送前沿用原图片路径；发送超时或结果未知不会补发。
查询期间不请求 Viewer；部署前需确认 Viewer 的谱面与本机一致、HTTPS 可访问且 QQ 可用。
固定 URL 指向当前谱面，旧消息会随 Viewer 资源更新；不承诺永久保留旧版本。
实测范围与结果见 [第二阶段性能报告](docs/performance/song-query/phase2/report.md)。

0.24.2 修正 `cover数字 + 图片`：本地已有该歌曲封面时直接提示重复，不重新上传；
首次保存后上传原图和 200/400 缩略图到 OSS。上传失败保留本地封面，说明失败原因，
不再提示通过重复发送 `cover` 同步；OSS 凭据或权限错误需管理员处理。

## 4. 启动与验证

```bash
python bot.py
```

首次启动会拉取公共曲库，并在后台下载、解压素材到 `assets/`；较慢网络下可能需要约 15 分钟。素材未就绪时图片命令会提示稍后再试。

确认 OneBot 已连接，发送：

- `青春达人`：检查基本收发。
- `xx是什么歌`：查询歌曲，将 `xx` 换为曲名或别名。
- 中心端 `xx歌在哪`、`xx在什么位置` 或 `位置1468` 查询国行选曲位次。按华立各分类的 `sort` 升序排列，同一首歌在多个分类中分别显示正数和倒数位次。
- `查自制 关键词`：搜索 OurTaiko 自制谱，返回曲名、谱师、难度星级和详情链接；发送 `查自制 关键词 第2页` 翻页。支持 `/查自制` 和 `太鼓 查自制`，沿用 `taiko` / `tsearch` 功能开关，无需绑定账号。
- 中心端 `分数线 歌名 目标Rating`：同时显示 Rating v1、v2 的最低良数、最多可数和预计 Rating，按无不可计算；v2 沿用精度不低于 75% 的成绩计入规则。
- `分数线 极 歌名 30` 等评价查询优先使用已有分数线。缺少目标分或必要配点数据时，若本机有对应的单人无分歧 TJA，Bot 会尝试推算并提示可能存在误差。推算结果仅用于本次回复，不写回曲库。
- `绑定 鼓众广场ID`：按 Bot 提示完成账号验证。
- `b30`：查询当前账号成绩图。
- `taiko2025` / `/taiko2025`：查询原版 2025 总结长图，支持 OneBot 与 QQ 官方 Bot，使用当前绑定账号；中心端成绩需在 2026 年 1 月 3 日后更新。与中心官方 Bot 的 `2025版本总结`（Viewer 报告）分别保留。
  官方 Bot 对大于 2 MiB 的总结图发送同尺寸 JPEG，避免大 PNG 在 QQ 中显示损坏；原 PNG 缓存继续保留。
- 使用 `taikoupdate` 或 `更新广场` 更新当前华立账号成绩。首次检测到当期合格、刷新最高段位或最高段位升金时，Bot 会先发玩家专属的过段图，再发原成绩变化图和祝贺语。重复更新或给较低段位补金不会触发。首次绑定自动更新也适用。
  自部署时，过段图需要在 `assets/dani_shoudan/` 下单独提供街机图层。公共资源包不含这些图层。缺少素材时仍会回复成绩和祝贺语。
- `更新hiroba`：同步已配置 Hiroba 凭据的账号。
- `测试hiroba登录`：私聊测试当前 Hiroba 绑定账号的个人登录，需要已保存个人凭据。
- `hiroba验证码 123456`：私聊提交本次登录收到的邮箱验证码，十分钟内有效，最多三次。
- `取消hiroba登录`：结束待验证的测试。测试仅核对登录后的太鼓番，登录态用后销毁，不保存到凭据库或写入成绩。
- `测试万代登录 邮箱 密码`：中心 Bot 私聊测试万代账号登录，无需绑定太鼓番或有游玩记录。密码区分大小写。
- `万代验证码 123456`：提交同一次万代登录收到的邮箱验证码，十分钟内有效，最多三次。是否需要验证码由万代决定。
- `取消万代登录`：结束待验证的万代登录测试。测试成功后确认官网登录状态并销毁会话，不保存密码、登录态或更改绑定。
- `u1` / `u2`：切换已绑定账号。

停止时按 `Ctrl+C`；下次进入目录、激活虚拟环境后再次执行 `python bot.py`。

## 5. 常见问题

- **安装失败**：确认 Python 为 3.11，并从仓库根目录执行 `python -m pip install -r requirements.txt`。
- **Bot 不回复**：检查 OneBot 反向 WebSocket 地址、连接日志和端口；若群功能曾被关闭，由群管理员发送 `开启taiko功能`。
- **401 / 403**：核对 `.env` 中的 Developer token 是否有效、已获批或已撤销；修改后重启 Bot。
- **429**：开发者当日额度已用尽，等待额度恢复。
- **图片提示资源未就绪**：等待后台下载完成，并检查 Viewer 网络连通性及磁盘空间。
- **手动成绩账号**：创建、认领和修改还需维护者提供的 `TAIKO_BOT_SERVICE_TOKEN`；可留空，不影响上述常用功能。

升级时停止 Bot，执行 `git pull` 和 `python -m pip install -r requirements.txt`，再启动。保留自己的 `.env`、`storage/`、`songs/` 和 `assets/`。

## 中心曲库维护

每日曲库发布后，中心从 [Taiko Wiki 的 ★10 全良难度表](https://taiko.wiki/diffchart/dfc/10?lang=ja) 同步 [ふよし](https://x.com/_fuyoshi) 的社区分级。Bot 和 Viewer 共用 `music_donda_list`。分支分别列出，成绩仍按曲号和表里谱读取。抓取失败、分组不完整、谱面不匹配或已知谱面缺失超过 5% 时保留旧表。部署后可用 `bash /opt/taiko-da2/publisher/production/catalog_refresh.sh donda` 单独刷新，内容相同时跳过写入。

每日歌曲任务将 OurTaiko 与 TaikoWiki 取并集，合入中心 `songs/song_data.json`，Bot 和 Viewer 共同读取。主要来源是 OurTaiko 的 `/api/v1/game/catalog`，加上 `/api/v1/charts?files=no` 的无文件条目；合并总数必须与数据库总数一致，否则回退完整分页。TaikoWiki 作为歌曲和元数据补充源，故障时使用最近有效缓存，不阻断 OurTaiko 更新。已有字段保留，仅补充缺失字段、`official_id`、`ourtaiko_ids` 和 ESE 路径。

虹 ID 直接使用 `id`，无虹 ID 的曲目沿用 `100000` 起的其他平台编号。平台转入街机、虹 ID 变更或重复曲目按上游持久 ID、完整 TJA 路径、唯一同名同难度证据归并。旧 ID 统一记录在新曲目的 `legacy_ids`；公共引用、旧歌曲链接与历史成绩读取使用这一份映射。原始成绩、历史字节及发布哈希保持不变，重复成绩保留分数最高的实际记录，不叠加游玩次数。官方 ID 仅供记录。

分类沿用 `shelf_status`：0 国行上架、1 未上架、2 其他平台。虹 ID 曲目按最新成功华立列表区分上架、未上架；无虹 ID 的曲目归入其他平台。TJA、音频或某一谱面缺失不阻塞其余曲目。

维护者可用 `python -I -m taiko_bot.offline.catalog_import --root /path/to/staging` 预览；`--cached` 使用完整抓取缓存，`--write` 原子发布曲库并备份旧文件。暂存目录需准备现有 `songs/song_data.json`、`song_id2tjapath.json`。分页不完整时保留上次完整缓存。

`python -I -m taiko_bot.offline.catalog_constants --root /path/to/staging` 使用 Viewer 已准备的固定版本 `.tja-runtime/calculate.py`，只补 CSV 中缺少的单人谱定数，保存 `catalog_constants.json` 的物量/星级校验证据。`--limit N` 可分批续算。既有定数行保持原值；双打、物量不一致和解析失败的谱面留空并记入报告。每日任务也会增量补算，可通过 `TAIKO_CONSTANTS_CALCULATOR` 指定同一计算器路径。

本地 ESE 找不到的谱面，从对应 OurTaiko 持久 ID 的 `/resources` 接口取得下载清单，流式校验 SHA-256、大小和课程星级后写入 `assets/catalog_sources/ourtaiko`。这些曲目以 `resource_source: ourtaiko` 标明路径根目录；不改动 ESE 仓库，也不替换已有可用文件。TJA 与 WAVE 音频一起校验，Viewer 下载和定数计算使用同一资源解析规则。

生产日更在曲库发布后启动 `catalog_images.sh`，补图与定数模拟并行。任务先修复已发布单人谱图片的读取权限，再从 Wiki 补图。缺图时用 [WHMHammer/tja-tools](https://github.com/WHMHammer/tja-tools) 从 TJA 渲染，校验难度、星级和已有物量，保留现有文件。Viewer 直接读取 `assets/fumens` 下的图片。任务最后以 `taiko-viewer` 身份打开每张有 TJA 和星级的单人谱图片，检查文件大小及图片完整性。未通过时会记录难度目录和曲号，任务返回失败。缺图会在下次日更重试，损坏的旧图需先核实并备份再替换。

离线维护可用 `python -I -m taiko_bot.offline.catalog_images`。渲染标题优先使用曲库中文名，无中文名时使用原名，不附加水印，不修改源 TJA。单浏览器、单页面、逐图处理，图像尺寸、单图时长和文件大小有上限。异常谱面记录在 `logs/catalog_image_report.json`。

补算同时只填充已验证单人谱的缺失物量，适用于既有与新增曲目，已有物量保留，供 Viewer 的同谱校验使用。

每日补图后自动执行标准资源包脚本的 `fumens` 范围，更新谱面包和总包；失败会保留重试标记。维护时可用 `scripts/build_open_resource_archives.sh fumens` 单独发布图片。开发验证和构建仍须使用现有内存隔离 wrapper，业务数据及生成结果不提交到源码仓库。

许可：[GPL-2.0-only](LICENSE)。
