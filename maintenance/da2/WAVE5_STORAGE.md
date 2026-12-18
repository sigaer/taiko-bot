# Wave 5 旧存储禁用与共享上传

## 已观测的边界

- 维护标记继续有效。config.json、userdata、makina、feature_handler、songs、data、独立段位状态共七处只读。只读防止修改，不能证明没有读取。
- QA 使用独立 systemd 身份、私有网络、临时目录、ProtectHome 和 ProtectSystem。MySQL socket 不可见，网卡仅 lo。按需只读映射公开谱面与资源包。目录导入器在冻结源上生成发布数据，和 Viewer 请求进程分开。
- Python 审计钩子拦截旧运行根、SQLite 与 MySQL 连接。Nuxt 预载模块观测常用 fs 和 net 接口。浏览器终轮记录未观察到拦截，Worker、Timer、Sync 正常退出。钩子不能覆盖所有原生扩展或未访问的分支。未重新执行 Wave 4 已验的 Bot 隔离写入。
- PostgreSQL 模式下 Viewer 的 getAccountDb 和 getBotDb 直接拒绝旧池，getUgcDb 也经前者。静态清单 viewer-storage.csv 扫描 server 下 TS，112 个文件命中，73 个含数据库调用，50 个含文件调用。bot-storage.csv 扫描 da2、taiko_bot 和 taiko_store，253 个文件命中，文件 233、SQLite 28、MySQL 6。按文件和类别去重，类别重叠，含工具、公共资产及兼容分支。命中数不能代替运行时调用数。没有断言整个共享 MySQL 的连接为零。
- 已封存 taiko_da2_wave5。6 个会话全部撤销，含第一次浏览器退出超时遗留的 1 个。QA 角色 CONNECT 为零，临时口令已移除。生产未发现本轮测试用户或两项测试来源的提交。保留必要的测试证据，未清理旧业务数据。后续处置只能限定到独立测试库和已确认可重建的候选目录。

## Miku 直连

共享服务现场保留。仅向本机 /uploadTaikoLogin 发送无 token 的空对象。5225 返回 400，37566 返回 404，站点本地 SNI 返回 503。400 仅说明进入参数处理，不能认定应用维护拦截生效。文件只读保护没有覆盖目录内全部临时写入。未使用有效凭据探测。

Sakura_bot 0f109591 已同步。新入口仅检查维护标记和 accepted-run.env 是否存在，任一存在或检查异常均拒绝 Taiko 旧写入。未读环境文件内容。10 项用例通过。共享进程尚未加载新入口，未重启、注入或停用共享上传。待共享站点安全更新时核实 5225 在解析输入前拒绝请求，37566 不暴露该路由，并检查非 Taiko 上传无回归。解除维护后仍须保持旧配置写入禁用。

## 未完成

全生态禁旧存储尚未通过。除 [Viewer 缺口](WAVE5_VIEWER.md) 外，旧 systemd 入口、定时曲库更新及存储清理、共享上传、账户生命周期和流量任务仍需在无旧挂载及凭据的候选环境验证。未确认身份、缺失历史与旧标识继续隔离，仅限制对应记录。
