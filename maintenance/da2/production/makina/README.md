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

## 正式曲库与独有谱面

解析器直接绑定 /opt/taiko-da2/runtime/charts/ese。OurTaiko 在私有命名空间使用只读 overlay，正式库优先，下层仅有原目录中七份独有 TJA。原插件目录保持不变。旧 ESE 路径、空挂载点、.git 和 systemd 挂载覆盖均不需要。

首次迁移前，在日更空闲时从仓库根运行 `python3.11 -IB maintenance/da2/production/makina/check_ese.py`。该命令只比较尚未收缩的 ESE 树，收缩后不能用于判断线上健康。OurTaiko 另按相对路径、SHA-256 和 WAVE 核对。安装时在本目录执行以下命令，先确认外部脚本与补丁匹配。

```bash
set -eu
dest=/opt/taiko-da2/makina
parser=/opt/openclaw-taiko/chart-adapter/releases/performance-r0-20261202/integrations/parser
patch --fuzz=0 -o "$dest/namespace.sh.new" "$parser/production_namespace.sh" < namespace.patch
bash -n "$dest/namespace.sh.new"
python3.11 -IB grant_reader.py
chmod 644 "$dest/namespace.sh.new"
mv "$dest/namespace.sh.new" "$dest/namespace.sh"
install -m644 adapter.py "$dest/adapter.py.new"
mv "$dest/adapter.py.new" "$dest/adapter.py"
systemctl restart taiko-da2-makina.service
```

ACL 仅在公开子树给原 taiko-tja-read 账号目录 r-x、文件 r--，保留原掩码及其他主体。日更安装从已有谱面和目录继承权限。不要给宿主父目录添加遍历权限。每次更新在最后替换 revision，监管进程据此重建解析进程。单个文件安装期间仍可能看到过渡状态。

在最内层按原身份验证 ESE 同设备同 inode、两库只读，复查 463、1500 的事件摘要，群外拒绝和独有谱面的音频引用。服务 active 单独不能说明解析器可用。回退优先恢复本版 namespace.sh 与 adapter.py 组合。若须退至迁移前，先按[交付矩阵](../../FINAL_DELIVERY_MATRIX.md)还原旧树，恢复 dcadfcf 的 adapter.py，重启同一服务并重查。网关和 PG 无需重启。
