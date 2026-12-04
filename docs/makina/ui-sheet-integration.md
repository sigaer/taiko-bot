# 0.37.0 真希奈 UI 与推荐长图整合

整合提交 `3d15c8a1faa9bd61a537c5507c2e1714a18e5cc2` 已合入 `main`，原候选分支为 `candidate/makina-ui-recommendation-integration`。保留两个来源分支的完整提交历史：

- 主线基点：`e12cb35f2df96f597bf9ff420225e7f70f4f0df0`。
- 真希奈 UI 2.0：`71231ea4d9cf8558f8b9b7d4735bc17b07e872f9`。
- 推荐长图与自动练习：[PR #14](https://github.com/sigaer/taiko-bot/pull/14)，`681ef016fd04550514396b0c15fd3c64a4fe5eba`。

两个来源没有 Git 文本冲突，但原 UI 的「接受练习」提示、步骤条及状态名称仍采用旧规则。本次统一为发放即开始、进入即结算：

- 未固定的练习显示「待游玩」，固定练习显示「已固定」；详情不要求先接受。
- 步骤为「开始记录 → 去游玩 → 更新成绩 → 自动核验」。投影仅额外传递起点是否确认的布尔值，不传递时间戳或原始成绩。
- 有成绩起点的未完成练习仅标记第一步完成；固定练习不增加已完成步骤，也不重置起点。尚无法建立起点时不标记开始，图片和文字兜底均提示更新成绩后再查看。
- 详情图片与文字共用状态提示；具体核验失败原因优先于通用提示。偏好说明、成长记录及空回忆说明也与新规则统一。
- 本人推荐查询和任意真希奈页面继续使用来源分支的自动开始、自动结算；每周配额、奖励规则、不可变账本和推荐目标不另作改写。

包版本与运行锁统一为 `0.37.0`。角色 PNG 随 wheel 打包。没有改动 Viewer 协议，不需同步旧运行树或 Sakura_bot。

## 2026-12-04 有界验收

命令均在 `/home/sigaer/taiko-bot` 执行，使用既有 memory 锁、QA vault 和独立临时目录；数据为合成输入。

```bash
bash scripts/makina/qa.sh test
bash scripts/makina/qa.sh test --sheet-only
git diff --check
```

- 真希奈：176 项通过，包含 26 个图片版式、实际 NoneBot matcher/OneBot 合成消息、图片失败文字兜底及新增 3 项整合回归。5 份冻结经济报告逐字节一致，外部访问违规 0。证据：`/var/tmp/taiko-makina-qa-vault/runs/qa-23530cd49ad4/evidence`。
- 新增整合回归：推荐表开始练习后直接查看新版详情；固定时保留原起点；进入原文字页面自动结算；重复查看不重复发奖；未确认起点时图片和文字一致且不显示已开始。
- 推荐表：25 项通过，覆盖冻结批次、换批、回顾、达成行上限、歌曲 ID、文字回退和长标题。使用系统字体构造临时资源目录，不读取生产资源，外部访问违规 0。CI 同时执行这一组用例。
- wheel 使用临时构建环境、已有离线 `setuptools 84.0.0` 和 `packaging 26.3` 构建，仅安装到 QA 临时目录。117 个相关模块、JSON 和 PNG 与源码逐字节一致，安装态导入和角色素材加载通过。
- wheel SHA-256：`bbe44e64f999bfeb62787fd90385f1d0689c033f7f7eb6394dd0f48b9cf6acf2`。构建、安装及 4 张合成预览证据：`/var/tmp/taiko-makina-qa-vault/runs/qa-2a90e799a8ff/evidence`。已目视核对固定与起点待确认详情图。

## 生产部署

2026-12-04 10:13（Asia/Shanghai）经用户授权，使用上述已验证 wheel、标准 `scripts/install_release.sh` 和既有 memory 隔离包装安装正式发行环境，随后执行：

```bash
TAIKO_DEPLOY_BOT_ONLY=1 bash scripts/deploy_taiko.sh 0.37.0 0
```

环境变量在 memory 包装器内部传入。部署脚本退出 0，`/opt/taiko-bot/current` 指向 `/opt/taiko-bot/releases/0.37.0`，旧 Bot PID 已退出。只重启 Bot；Viewer、公共 API、同步接收器、歌曲更新与推荐 Bridge 的 PID 保持不变，所有服务 active。

- 安装前逐文件核对 wheel 与主线源码，依赖锁中除 taiko-bot 外的版本均与原线上一致；安装后合成出图 3 张通过。
- 首次部署前检查发现当日公共曲库版本已前进。通过现有 `catalog_material --prepare` 维护命令刷新派生缓存，4,784 张谱面全部复用既有结果，节奏证据 1,435 张；只读检查随后通过，没有重算玩家推荐或改写成绩。
- 健康接口 HTTP 200，14/14 原连接恢复，启动日志错误 0，`NRestarts=0`。604 个安装文件与验收 wheel 逐字节一致，`pip check` 通过；配置文件哈希保持不变。
- 安装与合成出图：`/var/tmp/taiko-makina-qa-vault/runs/qa-3ad69ae8301e/evidence`（该轮末尾记录首次曲库版本检查失败）。索引维护：`qa-695438c9d924`；标准部署：`qa-9a753a2eb6e4`；部署后完整验收：`/var/tmp/taiko-makina-qa-vault/runs/qa-6d3ba36257a0/evidence/acceptance.json`。

未创建正式 GitHub Release、未主动发送真实 QQ 消息。手机聊天中缩放后的清晰度与实际响应速度尚待用户实际操作确认；Hiroba 两次完整快照等业务约束仍以来源分支规则为准。
