# MY MAKINA R2 次数重置后的回忆复验

**本项通过。** 在 `baa10877` 复核旧回忆的改写、收藏及已领资产。合成账号从 8 次、820,000 分开始。临时遮住 12 次、835,000 分的中间记录，跨周看到 9 次、955,000 分。补齐后可证明次数曾回退，原来的第 9 次不能支撑新的游玩、全连或推荐目标。

| 来源 | 缺页时的原收藏卡 | 恢复后同一张卡 | 累计入账 EXP / 星砂 |
| --- | --- | --- | --- |
| Wahlap | 955,000 分、全连、金合格 | 835,000 分，较起点增加 15,000 分 | 15 / 15 → 20 / 20 |
| Hiroba | 仅有一条无确定日期的目标记录，卡上为金合格 | 835,000 分，仅保留可证明的时间范围 | 0 / 0 → 5 / 5 |

两端都保留第 1 张的原键、编号、创建和收藏时间。Wahlap 保留已入账的目标各 10 和后一个周的开场各 5。两端新增的各 5 来自较早一周可证实的开场鼓点。没有再发目标或连周奖励。重复结算后两边的卡片标识和入账行均不变，均通过全量进度与固定回忆对账。

[六项回归](../../tests/makina/test_r2c_reset_album.py)还覆盖旧分享预览失效、另一首歌的收藏和已领物品原样保留、30 天纪念卡的练习日从 2 天改为 1 天、撤去缺证的长期挑战及重逢、同谱第 4 周从撤回到重新成立。换绑后若无任何可归属练习，保留原卡并显示「重新核对的一页」。固定纪念册沿用待核实状态，暂时隐藏失去依据的叙述。后续有真实突破时在原页恢复，不再解锁一次。

## 复跑

从仓库根目录使用装有测试依赖的 Python 3.11。SQLite 下列组合通过 33 项，另在最后整理后复测其中 14 项，外部访问违规均为 0。账号与成绩均为合成，未验证真实客户端。

```bash
export QA_RUN_TMPDIR="$(mktemp -d)"
export TMPDIR="$QA_RUN_TMPDIR" QA_EVIDENCE_DIR="$QA_RUN_TMPDIR"
unshare -n python -IB tests/makina/run_qa.py --patterns=test_r2c_reset_album.py,test_r2c_interruption.py,test_r2c_card_repair.py,test_r2c_goal_repairs.py,test_r2c_goals_memories.py
```

PG16 探针实际通过 2 项，用时 18.27 秒。先在独立测试环境配置 [laboratory](../../da2/db.py) 所需的 `DA2_TEST_SOCKET`、`DA2_TEST_PORT`、`DA2_TEST_DB` 及 `TAIKO_ALLOW_TEST_DB_MUTATION=1`。仅使用无 TCP 监听且已有空实验库的专用集群，不能设置运行模式或指定正式端点。[scratch_database](../../tests/da2/private_runtime.py) 在核实集群后创建一次性数据库并在退出时删除。

```bash
unshare -n python -B - <<'PY'
import os, sys, tempfile, pytest
from pathlib import Path
sys.path[:0] = [str(Path(p).resolve()) for p in ('tests/da2', 'tests/makina', 'packages/taiko-application/src', '.')]
from private_runtime import scratch_database

probe = """
import asyncio, pytest
from conftest import score_contracts, empty_score_database, _score_template
from test_growth_postgres import db, world
from test_makina_r2c_audit import ONE, publish, settle, sql
from test_makina_r2c_recovery import start, advance, interrupt

@pytest.mark.usefixtures('score_contracts', 'empty_score_database')
@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_card(world, monkeypatch, source):
    from test_r2b_goals import score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import WEEK
    w = start(world, source)
    w.fx.actor = ONE
    w.fx.offer([score(1)])
    w.deliver()
    settle(w)
    advance(w)
    settle(w)
    publish(w, 1, count=12, score=835000)
    key = w.fx.publication['commitId']
    w.rows[0].update(full_combo_cnt=1, best_score_rank=6, crown='gold')
    w.now += WEEK
    publish(w, 1, count=9, score=955000)
    card = 'SELECT number,favorite_at,recorded_at,memory_key FROM personal_memory'
    credit = 'SELECT id,week,kind,entitlement,exp,sand,bond FROM reward ORDER BY id'
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *a, **kw: None)
        settle(w)
        before = asyncio.run(w.command('makina 收藏回忆 1'))
        assert '金合格' in before and '已收藏' in before
        kept, = sql(w, card)
        paid = sql(w, credit)
        if source == 'hiroba':
            assert sql(w, 'SELECT kind FROM practice_event') == [('goal',)]
        else:
            assert '955,000' in before and '全连皇冠' in before
    advance(w)
    settle(w)
    page = asyncio.run(w.command('makina 回忆卡 1'))
    assert '835,000' in page and '已收藏' in page
    assert not any(word in page for word in ('金合格', '955,000', '全连皇冠'))
    assert sql(w, card) == [kept] and set(paid) <= set(sql(w, credit))
    assert not sql(w, "SELECT kind FROM growth_memory WHERE kind IN ('goal','gold','fc')")
    latest = sql(w, credit)
    print(source, 'credits', paid, latest)
    settle(w)
    assert sql(w, credit) == latest and sql(w, card) == [kept]
    with w.engine.ledger.snapshot() as conn:
        assert progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True)
"""
with tempfile.TemporaryDirectory() as folder, scratch_database() as db:
    os.environ['DA2_TEST_DB'] = db
    path = Path(folder) / 'test_album_pg.py'
    path.write_text(probe)
    raise SystemExit(pytest.main(['-p', 'no:cacheprovider', '-q', '-s', str(path)]))
PY
```
