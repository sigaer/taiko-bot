# MY MAKINA 第一轮开发交接

> 历史交接材料，仅用于复现当轮结果。当前候选的自选练习、生效日和回退要求请看[第三轮规则](r2-round3-contract.md)与[发布手册](r2-round3-runbook.md)。数据库升级后直接退回原主线有误发奖励和重复扣款风险。

[Owner 验收单](../../reports/makina/r2-owner-review.md) · [38 组图文](../../reports/makina/r2-review/README.md) · [功能矩阵与性能](../../reports/makina/r2-round1.md) · [长期策划](long-term-design.md) · [持续奖励](continuous-rewards.md)

**交接范围**　`candidate/makina-r2-round1`，只供独立评审。业务实现截至 `4ab98a2447bc4ea328eacc09fe2c5de8ab6ae31b`，对照基线为 `c4644b20632174e7443f2a5b28e2b664063a9aac`。交接提交只补材料。未合并、未部署、未切换羁绊经济。先读 [AGENTS.md](../../AGENTS.md) 和 [开发原则](../bot-development-principles.md)。

## 从远端开始

```sh
git clone --single-branch --branch candidate/makina-r2-round1 https://github.com/sigaer/taiko-bot.git
cd taiko-bot
git rev-parse HEAD
git diff --stat c4644b20632174e7443f2a5b28e2b664063a9aac..4ab98a2447bc4ea328eacc09fe2c5de8ab6ae31b
(cd reports/makina/r2-review && sha256sum --check --quiet SHA256SUMS)
```

检查清单覆盖 38 张 PNG、38 份 TXT、目录及离线查看页。只看样例可直接打开 `reports/makina/r2-review/index.html`。记录本次 HEAD，避免分支更新后混用样例。

## 在空白 Linux 环境复现

以下命令在仓库根目录、同一个 Bash 会话中运行，直接使用仓库已有的[体验入口](../../tests/makina/experience_r2.py)和[测试入口](../../tests/makina/run_qa.py)。无需原开发机的包装器、Bot 登录、Viewer、用户数据或私有素材。用 CPython 3.11 和独立临时目录。字体位置沿用[仓库 CI](../../.github/workflows/makina-r0-validation.yml)，缺少时才在测试机安装公开字体。

```sh
work=$(mktemp -d)
python3.11 -m venv "$work/venv"
source "$work/venv/bin/activate"
python -m pip install ./packages/sakura-taiko-contract ./packages/sakura-taiko-core \
  beautifulsoup4 pymysql ujson python-dotenv pillow==11.3.0 fonttools numpy==2.4.6 \
  jsonschema==4.26.0 httpx==0.28.1 fastapi nonebot2==2.5.0 \
  nonebot-adapter-onebot==2.4.6 nonebot-adapter-qq==1.7.3 orjson psycopg2-binary pytest==9.0.2
font=/usr/share/fonts/SourceHanSansCN-Medium.otf
if [ ! -f "$font" ]; then
  curl -fL --retry 3 https://raw.githubusercontent.com/adobe-fonts/source-han-sans/2.004R/SubsetOTF/CN/SourceHanSansCN-Medium.otf -o "$work/medium.otf" &&
    sudo install -Dm644 "$work/medium.otf" "$font"
fi
unset TAIKO_DA2_RUN_ID TAIKO_DA2_MODE TAIKO_CENTER_ROOT TAIKO_USERDATA_DIR TAIKO_R21_STATE TAIKO_MAKINA_STATE
export QA_RUN_TMPDIR="$work/scratch" QA_EVIDENCE_DIR="$work/evidence" TMPDIR="$work/scratch"
mkdir "$QA_RUN_TMPDIR" "$QA_EVIDENCE_DIR"
python -I -B tests/makina/experience_r2.py 'makina' 'makina 适用目标' \
  '@合成普通达成' 'makina 结算' '@合成金合格' 'makina 结算' \
  'makina' 'makina 共同经历' 'makina 周计划'
```

核对 `$QA_EVIDENCE_DIR/play-r2` 和[验收单的 07～13](../../reports/makina/r2-owner-review.md)。改用 `python -I -B tests/makina/experience_r2.py --interactive` 可逐条输入，`@退出` 结束。每次启动重建两金账号。`@合成普通达成` 和 `@合成金合格` 只发布模拟成绩，结算、授权检查、反馈和回执走现有实现。线上更新命令仅供核对文案，无需实际连接。

```sh
python -I -B tests/makina/run_qa.py '--patterns=test_r2_*.py'
for item in reports/makina/r2-review/*.txt; do
  cmp "$item" "$QA_EVIDENCE_DIR/r2-samples/$(basename "$item")" || break
done
python -B -m scripts.makina.simulate_bond
python -B -m scripts.makina.visit_metrics_qa
```

预期 109 项通过，外部访问违规为 0。`r2-samples` 生成全部 38 组，`cmp` 无差异。只重绘时用 `--patterns=test_r2_pictures.py`。原图环境为思源黑体 CN 1.000 Medium、Bold，Pillow 11.3.0。公开 2.004 字形与换行可能有差异，须核对数字、文字、按钮与遮挡。仓库内 SHA256SUMS 用于核对原件。

## 接手时从哪里改

| 问题 | 调用链与约束 |
|---|---|
| 入口与送达 | [QQ 入口](../../taiko_bot/runtime/player/makina.py) → [命令和发送](../../taiko_bot/makina/service.py) → [回执](../../taiko_bot/makina/visits.py)。按账号复核授权，确认送达后同事务登记访问和事件别名。失败保留补讲机会，奖励独立去重。平台确认后进程崩溃、多进程并发仍可能重复送达。 |
| 下一步和奖励 | [结算同步](../../taiko_bot/makina/growth_sync.py) → [目标编号索引](../../taiko_bot/makina/goal_shortlist.py) → [建议](../../taiko_bot/makina/goal_suggestions.py)。只读已送达的冻结目标，每档最多 8 项，旧库回退最多 48 项。空结果不证明历史上没有目标。保留原推荐、换批、奖励和权益。 |
| 人物与证据 | [经历核验](r2-experience.md) → [主事件选择](../../taiko_bot/makina/companion.py) → [人工短句](../../taiko_bot/makina/voice.py) → [页面投影](../../taiko_bot/makina/companion_projection.py)。旧履历不能补造成共同练习。缺证收起断言，回看可重复。 |
| 数据与规则 | [SQLite](../../taiko_bot/makina/continuous_schema.py) 与 [PG growth_006](../../da2/sql/growth_006.sql) 增加目标索引、访问及事件回执。按运行和账号隔离。[羁绊](../../reports/makina/r2-bond.md)只试算。[主动访问](../../reports/makina/r2-visits.md)只做离线汇总，旧日志无法还原主动访问基线。 |

## 验证边界与后续

- 默认 `python -I -B tests/makina/run_qa.py` 已通过 449 项，含上述 109 项。相同入口分别追加 `--sheet-only`、`--specialist-only`、`--rotation-only` 为 40、40、21 项，存在重叠。
- [数据库验证](../../reports/makina/r2-round1.md#results)需专用 DA2 实验环境。候选 9 项通过。基线与候选旧套件均为 12 通过、3 失败，涉及历史 Hiroba 凭据重放和两项空源检查。保持断言，后续先修复历史夹具再评估全域迁移。不要在业务库运行。
- [性能对照](../../reports/makina/r2-round1.md#cost)中，追加历史后 PostgreSQL 最大节点读取由 30,008 降至 96 行，文字中位数由 174.61 升至 251.86 ms。下一步优先检查建连与授权往返，保留发送前后复核。实机延迟、长期重复感及留存均未知。
