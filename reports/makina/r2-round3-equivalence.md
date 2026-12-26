# MY MAKINA R2 第三轮 · 缺页前后的事实、升金与已付权益

2026-12-26 UTC，在 `candidate/makina-r2-round1` 上独立复核[正式共同成长规则](../../docs/makina/r2-round3-contract.md)。以合成玩家的真实推荐签收、成绩发布和结算入口构造历史。对同一组成绩改变查看频次、暂时中断一页、恢复后重访。每个预期周次和奖励金额直接由场景算出，另以现有全量算法复核成就、累计进度和回忆。

**复核结论**　修正后的当前事实、后续奖励资格和个人最佳增量均符合下列场景的独立预期。缺页期间已入账的资产受保护，后续补证只发尚未支付的有效权益。有过临时错误给付的玩家和历史始终完整的玩家，其余额可能不同。测试逐条保留既有回执，并核对 EXP、星砂、羁绊与账本合计。

## 反例及复测

周次从候选生效周算起，按上海周一零点切换。表内金额指 EXP 与星砂各自的数值，目标的正常线为 900,000、金线为 940,000。游玩次数为来源累计值。

| 证据及操作 | 复核发现 | 修复后验证 |
| --- | --- | --- |
| 8 次签收。第 1 周缺失 12 次、909,000 分，随后回退到 8 次。第 2 周 9 次 915,000，10 次 955,000。合并查看或逐次查看 | 同周合并的金合格回执曾让补页再发普通 6。先发 10 再发 6，和分两次领 6、4 的结果不同 | 国服原已领 10 或 6+4，补页后均保留 10。Hiroba 两次采集跨周，原先只有升金 4，补证定位第 1 周的普通后应再得 6。两种来源均撤下失实的第 2 周金合格资格 |
| 第 2 周另外六张谱面已领取 20×4+10+6，同周再合并结算普通和升金 | 上限截掉 6，只付 4。这个 4 与真正的升金差额数值相同，仅看金额会误补 | 以原目标和同周普通达成核对覆盖范围。该周封顶 100，恢复后不能把截掉的 6 转到别周 |
| 第 1 周 12 次先达普通，次数退到 9。第 3 周恢复至 12，随后真正出现第 13 次，另两张谱面拿金 | 补页曾随错误的普通达成撤掉有独立凭据的升金，漏发三重奏 15 | 国服与 Hiroba 分别验证。12 次 920,000 后 13 次 955,000 的真升金定位在第 3 周，三张谱面合计目标 30，三重奏 15。若回到 12 次时已经是 955,000，13 次同分只保留第 1 周普通，目标合计 26，无三重奏 |
| 国服 8 次不变，元数据改到 955,000。第 2 周第 9 次仍是该分数，此后再有两张金合格 | 原来会借第 9 次的时间把先前分数改动写成第 2 周金合格，足以触发额外 15 | 第 9 次保留真实出勤。只确认原目标已达金线，周次未定，没有这次 PB 和三重奏 |
| 同谱同时签分数和全连目标。9 次 952,000、评价 7 后，10 次降到 909,000、评价 5 | 补页曾重复显示两次 PB 和两次评价提高 | 只保留 820,000→952,000 和评价 7 的原始发布。目标奖励合计 10 |
| 第 1 周 960,000、评价 7，随后降到 910,000、评价 5。第 3 周次数新增 1，百万分、评价 8、全良。同谱另有全连目标 | 分数回退可能误伤独立全连，或把增量夸大为 90,000 | 末局与最佳时间一致且晚于上一观察，保留第 1 周分数金 10 与第 3 周全连金 20，共同经历仅显示新增 40,000。缺少精确最佳时间时先重建可比起点，不能继续用该局作为新的金合格资格 |
| 国服只签分数目标，910,000→889,000→960,000，后一局具备独立精确时间 | 中断后曾将第 3 周误作普通首次达成，增量也从偏低的旧分算起 | 第 1 周普通、第 3 周升金。个人最佳依次提高 90,000 和 50,000，目标合计 10 |
| Hiroba 较早的缺页尚未恢复，但第 2 周已经有三份完整逐谱回执，8 次 820,000→9 次 915,000→10 次 955,000 | 缺页后的首份回执曾不能用作下一段起点，漏计普通 6 | 两段区间都在第 2 周，足以给 6+4 或一次 10。全程只占该周 1 个基础名额。与上表真实跨周的 4 分对照 |

另完成 14 组国服时间和计数反例检查。以上述百万分链路为起点，分别把最佳时间前移一秒、后移一秒、移至旧周，或让最佳分只回到旧值、评价只回到旧值、次数合并两局、次数曾回退。完整链及先缺后补两条路径都不能凭这些证据确认第 3 周新金合格。该组为定向探索，未计入下表自动化通过数。

## 不变的最终发布和实际皇冠

后续复测在第 9、10 局之后再做一次没有游玩的同步，把这次空同步作为缺页期间能读到的最新状态。按连续可见和先缺后补各走一遍。每次都在补证之前收藏了第 1 号卡。修复见 `4f70fa8`。

| 历史变化 | 恢复后应当可见的事实 |
| --- | --- |
| 9 局 880,000 全连，10 局 950,000 全良 | 两次 PB、两个独立时间的皇冠变化。撤下原先把两级合在一起的证据，不能保留第三条皇冠事实 |
| 9 局 880,000 全连，10 局同分同皇冠 | 两次练习。全连和 PB 都属于第 9 局，不再在最后一次同步出现 |
| 第 8 局次数未变时先改成 880,000、全连，9 局同分同皇冠 | 只确认 1 局练习。撤下 PB、首次全连和卡片中的相关描述，收藏编号不变 |
| 上一行另有原始全连目标 | 满足目标的现状可保留。不能把之前的皇冠改动记作第 9 局的首次全连 |

每次重看确认旧资产业务行仍在，事实和奖励不增加。以原始有效事件全量复算累计数据、固定页标题和日期。修订把全连加全良缩小为只有全良时，清除该账号的派生进度，下次结算即时重建。另见[同一局的羁绊](r2-round3-self-recovery.md)。

## 隔离复跑

按[共用验收环境](r2-round3-shared-tests.md)准备专用 QA 临时目录、隔离 PostgreSQL 实验角色和一次性数据库。不得使用生产库。SQLite 临时隐藏合成的父发布文件。PostgreSQL 在读取同一父发布时模拟不可用，保留缺页后各段的真实读取。测试结束清理临时库。

| 检查范围 | 结果 |
| --- | --- |
| [SQLite 单文件](../../tests/makina/test_r2c_equivalence.py) | 9 个方法覆盖 28 个合成档案，两次全过，44.738 秒和 37.618 秒。外部访问违规 0 次 |
| [PostgreSQL 单文件](../../tests/da2/test_makina_r2c_equivalence.py) | 12 项两次全过，82.67 秒和 73.39 秒，无失败或跳过。以 SLIM 合成成绩走正式授权和账本写入流程，复用同一套预期 |
| 旧版目标付款逻辑生成回执后恢复 | 5 组通过，覆盖两种来源、合并与分次查看、周上限截断 |
| 追加皇冠反例 | SQLite 单文件增至 10 个方法、36 组合成档案，所在的 8 文件共 100 项通过，233.118 秒。PostgreSQL 单文件增至 16 项，与自主练习补证共 53 项通过，234.13 秒 |

```sh
python -I -B tests/makina/run_qa.py --patterns=test_r2c_equivalence.py
unshare -n python -m pytest -p no:cacheprovider -q tests/da2/test_makina_r2c_equivalence.py
```

### 旧回执兼容复跑

以下命令在仓库根目录、已设置 QA 临时目录的隔离环境中运行。仅首次缺页期间切换到 `e10f17d` 的原始 [目标奖励模块](../../taiko_bot/makina/goal_rewards.py)执行发奖。确认所有旧回执都缺少新增的 `pass_event` 关联，再用当前代码恢复。断言每一笔旧回执保持不变，缺失的普通达成仅在确有未付权益时补足。全程没有直接编辑奖励或事件表。该项单测只核对旧回执读取，完整版本回滚另行验收。

```bash
(
set -eu
old=$(mktemp "${QA_RUN_TMPDIR:?}/old-goal-XXXXXXXX.py")
trap 'unlink "$old"' EXIT
git show e10f17d582648c281ddc9dc013e81e444b2a3eb7:taiko_bot/makina/goal_rewards.py > "$old"
python -I -B - "$old" <<'PY'
import json, sys
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from unittest.mock import patch

sys.path[:0] = ['.', 'tests/makina', 'packages/taiko-application/src']
from experience_r2c import _isolated
sys.addaudithook(_isolated)
import test_r2c_equivalence as eq
spec = spec_from_file_location('taiko_bot.makina.old_goal_rewards', sys.argv[1])
old = module_from_spec(spec)
spec.loader.exec_module(old)
case = eq.EqualEvidence()

@contextmanager
def old_issue(w):
    with eq.interrupted_history(w), patch.object(eq.goal_rewards, 'award', old.award):
        yield
        with w.engine.ledger.snapshot() as conn:
            rows = list(conn.execute("SELECT reference FROM reward WHERE kind='GoalReward'"))
            case.assertTrue(rows)
            for raw, in rows:
                case.assertNotIn('pass_event', json.loads(raw))

case.interrupt = old_issue
try:
    for source in ('wahlap', 'hiroba'):
        for batch in (False, True):
            case.grant_case(source, batch)
    case.test_a_capped_payment_of_four_can_also_cover_an_ordinary_pass()
    print('OK 5')
finally:
    case.doCleanups()
PY
)
```
