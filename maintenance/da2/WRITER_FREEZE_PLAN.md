# 写入冻结与剩余风险

|写入边界|已施加或要求的隔离|验证与解除条件|
|---|---|---|
|文件|R/config.json、R/userdata、R/storage/makina、R/storage/data/feature_handler、R/songs、R/data、P 共 7 个对象自绑定后 remount,bind,ro。没有移动、改写或清理内容|核对 mountinfo、inode、只读标志、FD 和两轮摘要。每次检查进程命名空间。不要用写入测试|
|上传|Miku server.py 的 uploadTaikoLogin 调用 taiko_login.py 读取 config.json，创建同目录临时文件后 os.replace。公共 API 另有写入协议，已停。反代精确返回 503，两 Miku PID 同时可见只读文件挂载，原子替换目标是挂载点|直接 5225、37566 仍提供其它业务。此保护阻止配置提交，无法保证直连也返回 503，仍可能创建临时文件。要求 Miku 在路由级统一拒绝并统计在途，或入口 ACL 证明无法绕过。不能停整台 Flask|
|消息与开关|/usr/lib/python3.11/site-packages/feature_handler/data/command-routing 下 delivery.sqlite3、recent_game 和成员文件为多游戏共享。另有共享 switch.db 与 /home/sigaer/config/bot_group_whitelist.json。Bot 当前打开的是 R 下独立 switch.db|只冻结 Taiko 角色、白名单、去重、method calls 和路由写入，核原所属方的键范围和最后事件。其它游戏仍会写共享文件，全文件变化不能判 Taiko 写入。不要挂载整个共享目录只读|
|MySQL|只查询 taiko，两个实际服务身份复核剩余连接；Admin 授权、异地任务、具备跨库权限者及未选库会话还需全局只读观察。禁止停共享实例或全局 read_only|DBA 使用专属 observer 交叉核对全局 PROCESS、performance_schema、InnoDB 事务、XA 和事件。仅对确定独占的旧登录实施重连隔离。当前无全局观察凭据，保持 HOLD|
|后台及远端|禁止 OpenClaw 重启命令、部署流水线、管理员脚本、手动修复/回填、自动恢复、QQ 回执、Hiroba/Wahlap、外部同步、OSS 封面和称号。OurTaiko 只经 API；共享渲染、镜像和网关保留|记录上游最后接收、队列游标、重试期限及对账摘要。远端权限和离线客户端不能通过本机进程清单证明|
|其他文件|V/.data、V/assets/data、开放资源、R/assets、年度临时区、授权文件和外部对象并非上述 7 个挂载的一部分|核对所属进程已停、版本清单和对象写日志。未完成独立存储审计，禁止当作完整封存|

## 未知操作的处理

按来源和 operation_id 建立私有账，记录请求摘要、业务事件键、前后水位、外部回执、SQL 事务、租约版本、重试次数和负责人。已完成只登记，未送出延后；已送出无回执时仅查状态，禁止盲发。对比分数 head、奖励、库存、支付、分享、邮件、删除和同步。结果矛盾或无法核对时隔离，优先保持拒绝授权。一次性手工判定必须附原始证据摘要。不得用清空 pending 或重置游标消除 unknown。

## 当前限制

窗口早于路由封锁开始，尤其要核对 15:13:14 到 15:14:48 的入口日志和在途效果。只读挂载无法撤销此前已打开的句柄。维护检查允许逐 PID、启动 tick、argv 摘要核准纯 cwd 命中的 bash/adb；其它命中一律拒绝。封存程序额外接受私有 reader.json 中人工复核的纯 argv 命中（本轮仅隔离导入的父 shell）。任何写句柄、业务 cgroup 或新进程不可据此豁免。

## 本次持久化

15 个 Taiko unit 在 /etc/systemd/system 下有精确条件覆盖，/etc/taiko-da2/maintenance 存在时禁止启动。taiko-da2-freeze.service 已启用，顺序在 basic.target 之前。四个站点的维护规则已持久化，无放行标记时默认返回 503。未重启主机。Miku 的专属路由已增加入口与替换前检查，9 项测试通过；共享进程未重启，现网仍依赖反代与配置只读挂载。直连处理器加载新版前不得把它计为已验收。
