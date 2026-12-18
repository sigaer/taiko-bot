# DA2 执行清单

**2026-12-14 Wave 3 更新**　[真实运行记录](WAVE3_RUNTIME.md) 和 [恢复判定单](WAVE3_RECOVERY_CHECKLIST.md) 为当前依据。现有独立运行批次已完成受控联测的一部分，旧记录中未建立 runtime 的描述仅对应当时时点。保持维护。

**生产现状为已停、保留维护、禁止开放写入。** 本轮手工操作与计划窗口分开记录。请先读 WINDOW_STATUS.md、MAINTENANCE_INVENTORY.md、WRITER_FREEZE_PLAN.md。包内仅提供候选分支代码、模板和脱敏汇总，不能当作授权文件。操作路径为 Bot 仓库根，使用审定的两个分支及锁定依赖。

## 只读预检

```sh
/usr/bin/python3 -IB maintenance/da2 --scope taiko-full --dry-run inspect
/usr/bin/python3 -IB maintenance/da2 --scope taiko-full --dry-run plan
/usr/bin/python3 -IB maintenance/da2 --scope taiko-full --dry-run seal
/usr/bin/python3 -IB tests/da2/test_maintenance.py
/usr/bin/python3 -IB tests/da2/test_maintenance_edge.py
python3 -m da2.ops.watch --scope taiko-full --dry-run metrics
python3 -m da2.ops.watch --scope taiko-full --dry-run isolate
```

inspect 不访问数据库。plan 只打印前置证据与精确 unit，不能视为实际验收。preview-edge 仅在尚未安装临时覆盖时预览。seal 的 --apply 对源只读，须保留原始退出状态，失败的片段不能作为完整水位。viewer-cut 和 da2.ops.final_score 仅在已验证的隔离环境中运行，指定 --scope taiko-full 及 --dry-run 或 --apply。测试入口 tests/da2/acceptance_cluster.py 需要专属 DA2_PG_BIN、DA2_VIEWER_ROOT 和受控构建目录。所有操作一旦出现 HOLD 立即保留现场，禁用自动重试写入。

## 计划窗口单步运行

```sh
/usr/bin/python3 -IB maintenance/da2 --scope taiko-full --dry-run "$STEP"
/usr/bin/python3 -IB maintenance/da2 --scope taiko-full --window "$WINDOW" --apply "$STEP"
```

WINDOW 匹配 DA2-八位日期-八位小写字母或数字。STEP 从 plan 逐一选择，禁止循环执行 apply。窗口目录 /run/taiko-da2/$WINDOW 与父目录均 root 0700，父目录仅允许该窗口。单一目录锁、root 0600 无链接的 STEP.approval 和 STEP.证据名。每份回执从 window.identity 获取 scope、window、step、boot、host、package、units、previous（前一份 approval 原字节 SHA-256，首次为 64 个零）。decision 为 OWNER_APPROVED，owner_record 指向已授权决定的摘要，issued 和 expires 为秒，生效期不超过 900 秒，checks 映射全部本步证据名至原件摘要。受控操作员根据既有授权与实际验证逐步签收，程序校验摘要并按序执行，不能证明材料陈述属实。不得自动制造批准、把 dry-run 结果当批准或将未完成状态补签成功。checkpoint 必须外部归档，重启后不盲续。

DB 审核由限权临时观察者进行。observer.json 仅在受控内存目录由密钥服务交付，含 server_uuid、observer、users 和 password。accounts 回执只含前三项。cwd-review 必须精确匹配 inspect 的人工复核映射。其他凭据只走 systemd 凭据，不上传原始文件。

- [x] 实机盘点，停专属 unit，保留共享服务，封入口，暂停备份 cron，七处只读，记录时间差。
- [x] 采集 MySQL 与八组文件摘要，隔离导入部分最终来源，完成对应读回与重放。
- [ ] 确认直连上传受控、共享 Taiko 键与所有外部回调冻结，核实全局会话、锁、事务、事件和未知操作。记录 15 域完整水位。
- [x] 独立单机实例、五个加密凭据、业务登录关闭、同机基础备份和归档恢复、定时检查上线。Owner 接受单机风险。
- [x] Viewer 88 张源表重核，全部 88 张表 113,522 行分批迁移，重复执行和备份恢复逐批复核。
- [ ] 生产数据全部到位后再核 WAL 覆盖、权限负测、告警响应和独立目录恢复。
- [ ] 完成全域迁移、身份隔离、历史断链处理、关系验证、业务重建与只写 PG 的验收。验证虹2025 下线和分享不可访问。
- [ ] 仓库、身份、成绩、成长、Web、Worker、调度、回调按层签收，验证业务单源和回滚。未通过不得放量。
- [ ] 归档变更、告警、恢复结果和 SHA，保留旧数据。当前未批准清理。
