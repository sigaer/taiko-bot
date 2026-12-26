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
