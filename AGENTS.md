# taiko-bot Notes

## Scope

- 这个仓库是 `taiko-bot` 的唯一开发源头。
- 后续 taiko bot 逻辑更新先改这里，不再先改旧 `/home/sigaer/taiko` 运行树。

## Data Contract

- 公共 JSON 数据通过 `https://viewer.sakura-bot.cn/api/taiko/*` 获取。
- 资源包通过 viewer 域名的 `api/taiko/assets/latest` 提供单一总包。
- 成绩更新与 Hiroba 同步统一走 viewer 的中心代理接口，权威写入只发生在当前中心设备。
- 自部署 bot 本地只保留读取缓存，不把本地缓存当作权威 `userdata`。
- 如果改动了数据集名称、manifest 结构、资源总包名称或中心代理路径，必须同步修改：
  - `taiko-bot`
  - `/home/sigaer/taiko/taiko-forum/taiko_viewer`

## Runtime Storage

- 私有运行态数据统一落在 `storage/`。
- 不要把 `songs/`、`assets/`、`storage/`、用户文件、cookie、导出的 JSON 提交进仓库。

## Release Sync

- 资源包更新后，先重新生成总压缩包，再验证 viewer 的 `api/taiko/manifest`、`api/taiko/assets/latest` 与相关代理接口。
- viewer 侧 API/资源协议变更后，再更新 README 和 `.env.example`。

## Git Workflow

- 默认使用正常提交信息，不附加 `[skip deploy]`；只有用户明确要求跳过自动部署时才使用该标记。该要求不改变标准部署入口。
- 每次完成一轮更新后，`git commit` 和 `git push` 都是默认收尾动作，不是可选步骤。
- 不能把“已完成但尚未推送”的状态当作完成态；只要这轮改动需要落库，就必须推到对应远端分支。
- 如果工作区里还有用户自己的未提交改动，提交时要只选中本轮相关文件，避免把无关文件一起带上。
- 除非用户明确要求只改不提，否则完成代码、测试通过后，应继续执行提交和推送。
- 主分支上的 Bot 运行代码或依赖有变更时，除非用户明确要求暂不部署，否则定向验证通过后默认构建、更新发布清单、提交推送并部署，无需另行确认。使用 `scripts/deploy_taiko.sh VERSION 0`，部署后核对 `taiko-da2@bot.service`、实际加载的版本和本次修改的行为。

## Bot Development Principles

- 开发前遵循 [Bot Development Principles](docs/bot-development-principles.md)：定向核查、定向验证、保护真实数据、独立工作包与尽早交付 Bot 体验。
- 推荐算法试点必须保留不可变 M0，使用相同输入进行对照；缺少可靠证据时完整回退。候选实现不代表获准替换生产默认或部署。
