# MY MAKINA R2 首次复制前校验与只读服务冷重试

发布脚本和系统服务都没有执行。以下结果来自临时合成制品、命令记录器和独立网络命名空间。迁移、回退和真实窗口的检查顺序见[数据库验收](r2-round3-database.md)和[发布复查](r2-round3-release-audit.md)。

## 修复前的两个反例

1. 提取[部署入口](../../scripts/deploy_taiko.sh)首个 Python 片段。命令行和清单均为实验版本 99.2.1，包内 `METADATA` 是 99.2.0。旧片段允许继续，且没有检查运行环境或 Bot 包摘要。安装器会先替换共享发布文件，稍后才在启动前核对摘要。
2. 假设安装已更新挂载和单元文件，尚未重启进程便中断。给两个辅助安装器的重启判断片段传入冷启动标志，所有文件差异设为零。旧逻辑只记录对 public 的 enable 和 start，已运行进程不会重新加载。titles 和两项 loopback 都没有重启请求。

## 修复和边界

- [发布程序](../../maintenance/da2/production/publish.py)复用原摘要算法。Bot 首次复制前和启动前两次校验 runtime 的 node、guard.mjs、launch.py，以及 Bot 整棵文件树。Bot 唯一的 dist-info 目录及 Version 字段须与清单和命令版本一致。Viewer 保留原检查时机。正式制品仍要另行检查权限、链接和资源，见[构建验收](r2-round3-packaging.md)。
- [原调用器](../../maintenance/da2/live_edge.py)只传 PATH。两个辅助命令现在只收到同一固定 PATH 和显式冷启动标记。冷重试会重新启动 [public](../../maintenance/da2/production/install-public.sh)，对 titles 与 [loopback 的 worker、sync](../../maintenance/da2/production/loopback/install.sh) 只请求 try-restart。未运行实例仍按套接字请求激活。正常热更新没有文件变化时保留原处理方式。
- 公共接口原有 45 轮探测。首次读取称号的[本地等待](../../taiko_bot/services/title_catalog.py)上限为 29 秒，超过原调用器的 20 秒。现在公共安装器整体上限 120 秒，称号和曲库请求分别最多 35 秒、10 秒。保留原内容断言。探测异常或整体超时立即终止后续安装。loopback 保留 20 秒上限。

## 验证记录

运行[新增回归](../../tests/da2/test_makina_r2c_cold.py)时只提取首次校验片段和两段服务判断逻辑。用合成文件计算摘要，替换实际命令调用。Bash 服务记录器没有可用的外部命令。覆盖版本分歧、内容修改、启动复查、独立 Viewer、探测超时、冷热更新与相同或不同文件。8 项新增、2 项既有重试和 7 项打包测试全部通过，用时 0.77 秒。三份 shell 文件通过语法检查。

```bash
unshare -n python -IB -m pytest -p no:cacheprovider -q \
  tests/da2/test_makina_r2c_cold.py tests/da2/test_makina_r2c_release_audit.py \
  tests/da2/test_makina_r2c_package.py
```

另将主机相关的路径存在性判断指向临时空目录，禁止启动外部进程，原发布器[11 项回归](../../tests/da2/test_live_publisher.py)均通过。正式窗口仍需核验服务实际加载路径、状态、两项 API 返回和耗时。公共接口的称号读取可能按需唤起称号套接字，进一步触发目录刷新。此次没有访问该接口或上游。

## 同版本保护回退与日历

原主线和保护程序同为 0.51.1。只核对版本时，即使未经保护的旧主线也能通过自己的整树校验。试验还发现只导出部分批准值、把冷启动标志写成 `true`、用过期的覆盖包搭配它自己的旧清单，都有造成错误切换的风险。

[切换检查](../../maintenance/da2/bot_transition.py)在首次复制和已安装的发布程序启动服务前分别核实独立批准的阶段、版本、完整摘要与安装路径。代码目录及其外层必须是 0755，文件为 0644 或 0755，均归发布身份所有。链接、字节码和特殊文件拒绝。只比对内容摘要无法检查这些属性。保护回退必须另带私有 JSON，其 SHA-256 编入审核过的工具。声明绑定完整原程序、17 份覆盖文件及最终保护程序摘要。整树仍按原算法现场重算。后续重做保护包必须重新演练并更新此处校验。

- 首发从已批准制品读取 `STARTS` 字面值，检查唯一赋值、上海时区和未来周一。发布身份不导入 Bot 代码。模拟检查期间跨到周一时，进程启动前再次拦截。此时前序服务可能已经启动，值班人须再次停写核对。已经启用的版本按冻结日历恢复。
- 同代热更新要求当前有运行进程，读取其私有挂载内的实际日历，检查前后主进程号一致。热退至 0.51.1、冷启动标志拼错或残留审批变量均会停止。没有提前解析 `/proc/<pid>/root`，避免读到主机视图。两个隔离挂载的进程各自持有独立的合成程序。六组交叉验证中，只放行同日起点的一组。另五组均拒绝。
- 直接在私有暂存树使用[制品校验](../../maintenance/da2/production/publish.py)的 `verify_bot()`。部署入口、真实服务与主机安装目录未调用。临时挂载覆盖 `/opt/taiko-da2`，只复制候选管理模块、实验清单和实验程序。1 月、2 月两种日历的整包各执行首发、恢复，加保护回退共五组通过。每组分别改动获批摘要的后 54 位、追加篡改模块字节，共十次拒绝。还原原内容再次通过。实验目录已删除。
- [新增误用回归](../../tests/da2/test_makina_r2c_transition.py)、上述冷重试、保护回退、打包和[原发布器](../../tests/da2/test_live_publisher.py)在同一隔离环境跑完 **40 项通过**。敲错摘要或遗漏声明必须停止，不能改用旧脚本继续。

```bash
# 仅在 QA 环境，私有挂载遮住主机上的可选目录客户端
unshare -n --mount --propagation private bash -ec '
  mount -t tmpfs tmpfs /opt/taiko-da2
  export PYTHONPATH="$PWD:$PWD/packages/taiko-application/src"
  python -B -m pytest -p no:cacheprovider -q tests/da2/test_live_publisher.py \
    tests/da2/test_makina_r2c_{cold,transition,release_audit,package}.py
'
```

[窗口操作说明](../../docs/makina/r2-round3-runbook.md)给出完整参数。`resume` 属于批准人对是否已经启用的判断，工具没有创造第二套生产生效记录。维护前后都应保存审批摘要、原日历和实际启用时间。

## 外围依赖

按[目录安装器](../../maintenance/da2/production/install-catalog.sh)的实际路径做存在性检查。三份 Viewer 渲染脚本、Playwright 入口、TJA 运行文件、Chromium、Node 均非空。七份公共 ZIP 文件在现有公开目录均非空。`flock`、`runuser`、`rsync`、本机 PG 16.16 的 psql 均可定位。主脚本、目录安装器、公共接口和 loopback 安装器的 `bash -n` 均通过。这里只查可达性，没有读取曲库内容、重算归档、调用外部接口或执行安装。正式调用会运行既有的元数据检查，仍需在窗口核实安装账号和服务用户实际权限及启动结果。
