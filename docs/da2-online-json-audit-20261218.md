# 2026-12-18 · 在线服务 JSON 文件使用核查

对象：本机所有常驻的 taiko 服务（Bot、Viewer、worker、sync、timer、public API、titles、
loopback、Makina）和定时任务（practice、catalog、backup、watch）。方法是在生产机上直接看
每个进程的挂载命名空间、私有目录内容、打开的文件描述符和 systemd 沙箱配置，不是只读代码。

## 结论

**没有任何在线服务把 JSON 文件当作成绩或曲库的数据来源。** 权威数据全部在 PostgreSQL
（`da2_slim` 六表与 `da2_catalog`）。仍然存在的 JSON 文件分三类：由 PG 即时生成、用完即弃的
投影；随代码发布的静态配置；输出与遥测。第一类原有两处：练习恢复任务那处已在 0.48.6 去掉，
Makina 解析器那处保留，原因见下。

> 核查之后，旧 `userdata/` 下的全部 JSON 已于 2026-12-18 删除（目录保留为空）；下表描述的是
> 删除前的状态。

## 证据

| 检查 | 结果 |
| --- | --- |
| 旧 `userdata/`、`songs/`（`/home/sigaer/taiko`） | Bot/Viewer/worker/sync/timer/public/titles/loopback 的命名空间里整个旧目录不可见（`ProtectHome=yes`）；Makina 对这两个目录设了 `InaccessiblePaths`。两个目录自 2026-12-14 15:13 起没有任何文件被修改，没有进程持有其下的文件描述符 |
| worker / sync / timer / Viewer / public API 的私有 `/tmp` | 没有任何文件 |
| Bot 的私有 `/tmp` | 3 个文件：内存指标 `metrics/taikobot/<pid>.json`、matplotlib 字体缓存 `fontlist-*.json`、1 张 PNG |
| Bot 可见的旧目录内容 | 只有按路径只读绑定的资源：字体、模板、图标、封面、称号/段位牌图片、谱面图；其中 JSON 仅 `assets/dress` 下 1 个静态描述文件 |
| Viewer | 运行目录里的 JSON 只有构建产物与清单（`package.json`、Nuxt payload、practice-player `release.json`、称号切片 `manifest.json`、`tja-runtime` 参数）；按关键字检索服务端代码，读文件的位置是 OIDC 配置、播放器清单和 TJA 谱面，未发现读取成绩或曲库 JSON |
| nginx | `viewer.sakura-bot.cn` 全部反向代理到 Viewer 服务，没有直接提供 JSON 文件的 `root`/`alias` |
| 每日曲库任务 | 主脚本 `catalog_refresh.py`、`random_increment.py` 通过 HTTP 取上游数据后写 PG，未见 JSON 文件读写；`ese_refresh`、`catalog_ancillary` 未逐行核对 |
| 其他进程 | 机器上另有一个长期运行的 `nb run`，工作目录是 `/home/sigaer/miku-other`，与 taiko 无关，未持有 taiko 文件 |

随代码发布的静态 JSON（不是数据存储，随版本更新）：Makina 规则/成就/偏好定义 5 个、年度总结
schema 与称号参照表各 1 个、`da2_identity/source_layout.json`、随机常数模型的输入参数 2 个、
发布清单 `release.json`、Makina `public.json`。

对外接口（`api/taiko/*`、`api/content/*`）返回的是 JSON 格式的 HTTP 响应，内容来自 PG 查询，
不涉及文件。

## 由 PG 生成的临时 JSON 投影

1. **Makina 谱面问答**（`taiko-da2-makina.service`）。`makina/adapter.py` 每次启动经
   `taiko-da2-makina-catalog` 套接字从 PG 取出 `song_data.json`、`song_alias.json`、
   `song_id2tjapath.json` 三份投影，写进一个临时目录交给隔离的解析器子进程，退出即删除。
   解析器是独立发布的包（`/opt/openclaw-taiko/chart-adapter`），按设计不能访问数据库
   （`InaccessiblePaths=/run/taiko-da2-pg`）。要去掉这三份文件，得改解析器让它直接走套接字，
   或者放开它的数据库访问；后者会削弱现有隔离。
   这个解析器不在本仓库，是另一个项目在 2026-12-02 冻结的发布包；本轮没有改它。文件内容来自
   PG、只存在于该次启动的临时目录，不会与 PG 产生分歧。
2. **练习恢复任务**（`taiko-da2-practice.timer`，每 2 分钟）——**0.48.6 已去掉**。此前
   `practice.py` 每次运行从 PG 生成 `songs/song_data.json` 写进私有 `/tmp`。核对后发现 PG 模式下
   曲目、别名、目录版本、上架范围全部经 `da2.catalog` 从数据库读，这个文件没有任何代码打开；
   用审计钩子在与该服务相同的沙箱里跑只读探针，确认不物化时不打开任何 JSON、`songs/` 目录也
   不需要存在。同一次发布把 `planned()` 从冻结的旧表 `score.business_head` /
   `score.current_seal` 改到 `da2_slim`。
   - 单元里的 `TAIKO_R21_STATE` 指向 `/home/sigaer/.taiko-owner-review/…/状态`（115 个 SQLite
     文件和 1 个 `inputs/catalog.json`），但该服务 `ProtectHome=yes`，这个路径在它的命名空间里
     不可见；PG 模式下推荐批次状态在 `portfolio.*` 表里。这些文件是旧模式的遗留，未被读取。

## 输出类

- `/home/sigaer/taiko/output/developer_userdata_exports`：Bot 可写的开发者导出目录，目前为空。
  这是导出功能的落点，不被任何服务读回。
- `/var/lib/taiko-da2-backup/current.json`：本地备份清单，由备份任务写、运维读。
