# 成绩证据保留与上线方式

## 问题

真希奈只在已核实的历史能证明“目标是在接取之后达成”时才发练习奖励。读取端要从目标基线走到当前成绩，沿途每一代都要读到发布回执和那一代的成绩对象。`PublicationStore.collect()` 原先只保留当前和上一代，所以玩家连续更新成绩 4 次以上才去「推荐歌曲 换一批」或打开真希奈时，中间几代已被回收，目标只能显示已达成，奖励结算不到。

## 做法

- `collect(generations=N)`：默认仍是当前 + 上一代。更多的代数只多留回执和 `current` 成绩对象，不留历史文件；N 限制在 2..32，祖先成绩对象累计不超过 64 MiB。
- 写入方统一传 `taiko_store/retention.py` 的 `SCORE_EVIDENCE_GENERATIONS`，现为 **8**：一次游玩在之后 9 次成绩更新内仍可核实并结算。合成数据估算典型玩家（1000 行成绩）最多多占约 4.4 MiB。要调整只改这一个常量。

## 谁在写成绩

三个写入方都运行 `/opt/taiko-bot/current` 里安装的同一份 `taiko_store`：

| 写入方 | 进程 | 何时加载代码 |
| --- | --- | --- |
| Bot | `taiko-bot.service` | 常驻，重启后生效 |
| 成绩同步 | `taiko-sync-receiver.service`（Sync Dispatcher） | 常驻，重启后生效 |
| Viewer | `taiko-viewer.service` 为每次写入新起的 `python -I -m taiko_store.bridge` 子进程 | 每次新起，切换发布指针后立即生效 |

Viewer 仓库没有 `taiko_store` 的副本，它通过 `TAIKO_PYTHON_EXECUTABLE=/opt/taiko-bot/current/bin/python` 使用 Bot 的安装包；bridge 的消息、manifest 和路径都没有变化。所以 **Viewer 不需要改代码，也不需要重启**。

## 上线要求

写入方对保留代数的要求不一致时，要得少的一方会把另一方多留的几代回收掉，修复就对这部分玩家无效（不会损坏数据，只是退回原来的行为）。因此：

- 含 `taiko_store` 改动的版本必须用**完整部署**（不带 `TAIKO_DEPLOY_BOT_ONLY=1`），让 Sync Dispatcher 一起重启。
- `scripts/deploy_taiko.sh` 已加检查：Bot-only 模式下，如果新版本的 `taiko_store` 与正在运行的版本不同，脚本会在切换之前拒绝执行。
- 切换瞬间仍在运行的旧 bridge 子进程最多再按旧规则回收一次，影响限于当时正在写入的那位玩家，之后自行恢复。

## 上线后核对

- `taiko-sync-receiver.service` 的启动时间晚于切换时间。
- 任选一位更新过 3 次以上成绩的测试账号，`commits/` 下保留的回执数应多于 2（上限 8）。
- 上线前已经断链的目标找不回回执，仍然结算不到。

## 未验证

本说明中的服务名、路径和部署行为来自两个仓库的源码与服务文件；没有在服务器上执行过。部署脚本的新检查只做了语法检查，并在本地两棵源码树上确认了摘要会随 `taiko_store` 改动而变化。
