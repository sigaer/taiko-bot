# Makina 太鼓公开查询

原网关启用 `taiko-public-tja` 与 `taiko-knowledge`。仅这两个工具的太鼓数据接入 DA2。原文件阅读器、`openclaw-taiko-chart-adapter.service` 及其停用配置保持不变。

## 数据流与运行身份

- 谱面分析仍由原插件检查 QQ 当前请求、群白名单、账号和会话，调用回环 18794 上原解析器。新监管进程只接收固定三项公开资料。原隔离脚本把当前 PG 一致性快照的临时序列化结果和只读谱面素材映射给 `taiko-tja-read`。该账号看不到宿主 PG、私人数据或网关配置。每次分析前后继续核对白名单及当前数据，切换曲库、别名、谱面映射或资源目录后重建隔离视图。PG 不可用时不给出旧结果。
- 资料查询使用 `taiko-knowledge` 原工具定义、目录限制及脱敏函数。仅 `taiko-songs` 改走本机 Unix socket，其他来源仍是筛选过的静态资料。单行 JSON 若因曲名或标签命中整行脱敏，按字段分行后仍执行原脱敏。原始配置和输出均不写日志。
- 两个 socket 分别只允许 root 监管进程、openclaw 查询，服务内再次核对对端身份；它们使用同一个 `taiko-worker` 模板、既有加密凭据、只读 `da2_catalog_app` 会话和固定公开名称。没有新数据库账号、权限或外部地址。不得向插件授予 PostgreSQL 直接连接能力。

## 首次发布

1. 保存原知识插件的 `index.mjs`。从隔离保留的公开资料目录运行 `python3 -IB seed.py 目录`，输出给已有迁移用的 psql。脚本在事务内切至 `da2_catalog_loader`，仅补入七个缺项，不覆盖已有内容。该程序不安装到运行服务。确认白名单 19 项和三项谱面资料均在当前 PG 发布中。
2. 以 root 将 `catalog.py`、`adapter.py` 和 `public.json` 安装到 `/opt/taiko-da2/makina/`，将本目录的 socket、service 单元复制到 `/etc/systemd/system/`。两个服务模板以相同文件内容安装，使用 `install -m644 ./*.socket ./*.service /etc/systemd/system/`。执行 `systemctl daemon-reload` 和 `systemctl enable --now taiko-da2-makina.service taiko-da2-makina-knowledge.socket`。原退役单元保持停止。
3. 使用 `patch -o 新文件 原插件/index.mjs < knowledge.patch` 在隔离目录生成知识插件，与同目录新模块 `songs.mjs`、原插件 `allowed-files.json` 一同验证。保持原 openclaw 身份、属主和模式，先安装新模块，再用同文件系统重命名替换入口。由网关原账号执行 `openclaw plugins reload taiko-knowledge --json`，核对仅该插件加载成功、不可要求网关重启。后续已装过补丁的版本只更新变化文件。
4. 验证同一首歌的原谱面位置与事件序列、群外拒绝、白名单资料分页、中文别名检索、越界资料拒绝。无需向群或私聊发消息。检查网关 PID 不变，旧文件 socket 与原谱面服务未启动。

## 单独切换 ESE 的候选配置

此配置仅改变 Makina 单元的挂载视图。OurTaiko 连同独有谱面保持原位。宿主机、离线工具、PG 权限及原解析器不变。没有自动清理步骤。

1. 在中心机、日更未运行时，从本目录运行 `python3.11 -IB check_ese.py`。它逐一比较旧 ESE 的 TJA 及音频相对路径和 SHA-256，并报告新增资源。遇到旧版漂移时，先核对发布记录和实际索引，不能据此反向覆盖正式文件。脚本成功只证明文件检查通过。
2. 先检查宿主 `production_namespace.sh`，确认在正式目录没有 `.git` 时可跳过遮盖。若它强制要求该目录，先在隔离环境调整外部脚本的条件，不能为此在正式曲库创建 Git 目录。用临时私有挂载验证原脚本、原身份和原 ACL 能读取、不能写入，且只见公开资源。不要扩大目录或数据库权限。
3. 核对线上 adapter 与候选的差异，保留原文件。批准发布后替换 `/opt/taiko-da2/makina/adapter.py`，只将示例配置装到 `/etc/systemd/system/taiko-da2-makina.service.d/60-da2-ese.conf`，避免覆盖已有配置。运行 `systemctl daemon-reload` 和 `systemctl restart taiko-da2-makina.service`。单元没有收到就绪通知，需实际调用解析器验证。
4. 在最内层解析进程核对 `/sources/ese` 与正式曲库同设备同 inode、只读；OurTaiko 的挂载保持不变。核对 ESE 463 和 OurTaiko 1500 的路径、音符与事件序列，再抽查原有独有谱面、群外拒绝和越界访问。日更用隔离副本模拟两次真实发布，检查旧解析进程退出、新内容可见。标记只能识别已完成的发布，不能让整个日更成为原子操作。
5. 任一项失败就撤下本次新增配置，恢复原 adapter，重新加载单元并仅重启 Makina，再做同样的查询。不要重启网关，也不要向 QQ 发消息。
6. 切换本身释放 0 字节。另行把仍须读取旧树的离线命令指向只读正式目录，区分需要 Git 工作树或写入的工具。确认本地可恢复、回退路径和下一次自然日更后，再单独决定收缩旧工作树。不要删除 Git 对象、保留版本、独有 TJA 或数据库备份。
