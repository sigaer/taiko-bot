# 2026-12-03 工作区收敛

按用户要求，本地及远端只保留 main，业务代码采用已部署的 0.35.1（dcdd72db12b3f8df47585e498419017d363863a3）。

未上线只读查谱候选、推荐校准实验、旧工作树和 stash 均通过本次多父提交保存在 main 的祖先历史中；本次历史归档不表示实验实现已通过验收或进入生产。

- 未提交只读查谱及脱敏历史反馈：239a258。
- 未提交推荐校准实验：24f5e2a。
- 其他原始分支、工作树及 stash 的完整 SHA 见同目录 history-index.json。可用 git show SHA:path 查看，无需保留旧分支或运行副本。
- Viewer Bridge 改为使用 /opt/taiko-bot/current，统一跟随当前生产环境；其余长期驻留服务重启以释放旧解释器映射。
- 清理范围为 taiko-bot 仓库及其注册工作树、/opt/taiko-bot 的旧发行包和回滚目录。业务数据、历史成绩、Publication、歌曲资源、配置、密钥与数据库保持原位。

## 完成验证

- 本地删除 60 个非 main 分支；远端原子删除 35 个非 main 分支；删除 16 个额外工作树；stash 清空。所有原始提交在删除前已逐一核实为 main 祖先，且 main 已先推送远端。
- 删除安装版本 0.26.5、0.28.0、0.35.0，移除整个 rollback 目录（8 组），清除 19 个旧 taiko_bot wheel、临时构建 wheelhouse 和主工作区旧 build/egg-info。只保留当前 0.35.1 安装版本及其 Bot wheel。
- main 的业务包、共享包源码、pyproject.toml 和 runtime-lock.txt 与 dcdd72d 逐文件一致；未上线实验没有进入当前源码或安装包。
- 当前安装环境的 Viewer Bridge 合成测试 21/21 通过，禁止真实网络、生产配置和业务数据访问。证据：`/var/tmp/taiko-onebot-block-qa/runs/qa-947885bae597/evidence`。
- Bot、Public API、Sync Receiver、Song Update、Viewer Bridge 均 active，NRestarts=0；歌曲 API 与同步健康端点 HTTP 200，Bridge 无凭据访问 HTTP 401。进程/服务引用扫描只剩 0.35.1，无旧版本待清理。
- 当前 0.35.1 中 OneBot 3889003795 与两个官方 OpenID 的静默屏蔽保持不变。
