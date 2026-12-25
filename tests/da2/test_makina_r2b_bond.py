"""Bond cutover, gifts and the preferred name on PostgreSQL, with no SQLite fallback."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os

import pytest
from test_growth_postgres import db, execute, world  # noqa: F401 - reuse the isolated business fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]
DAY = 86400


def query(w, statement, *args):
    with w.engine.ledger.snapshot() as tx:
        return [tuple(row) for row in tx.execute(statement, args)]


def play(w, songs, *, at=None, **values):
    from experience import iso
    w.now += 120
    for row in w.rows:
        if row['song_no'] in songs:
            row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                       update_datetime=iso(at if at is not None else w.now - 20), **values)
    w.publish(w.now - 5)
    asyncio.run(w.command('makina 结算'))


def opening(w, week, **amounts):
    """A synthetic earlier balance in its own closed week."""
    from taiko_bot.makina.economy import load_rules
    from taiko_bot.makina.ledger import credit
    from taiko_bot.makina.weekly_budget import ensure_week
    rules = load_rules()
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as tx:
        ensure_week(tx, grant, week, w.now, rules, w.engine.policy)
        credit(tx, w.fx.player, dict(week=week), rules, 'Fixture', 'opening', w.now, '', '', **amounts)


def test_cutover_late_sync_gifts_and_concurrent_settlement(world, monkeypatch):  # noqa: F811
    from taiko_bot.makina import bond_catalog
    from taiko_bot.makina.reward_weeks import WEEK, week_start

    w = world()
    week = week_start(w.now)
    cutover = week + WEEK
    monkeypatch.setattr(bond_catalog, 'SCHEDULE', ((cutover, bond_catalog.TABLES[0]),))
    assert '初次见面' in asyncio.run(w.command('makina 羁绊'))
    opening(w, week - 4 * WEEK, bond=28, exp=1400)
    w.now = cutover + DAY + 60
    home = asyncio.run(w.command('makina'))
    assert '羁绊到 5 级' not in home
    page = asyncio.run(w.command('makina 羁绊'))
    assert '值得信赖' in page and '已有点数没有变' in page
    assert query(w, "SELECT value FROM makina_setting WHERE name='bond.adjusted'") == [('5',)]
    gifts = "SELECT item_id,source_reference FROM inventory_entitlement WHERE source_reference IN ('bond/4','bond/5') ORDER BY item_id"
    expected = [('bond_background_dawn', 'bond/4'), ('bond_frame_together', 'bond/5')]
    assert query(w, gifts) == expected

    # Six replays under the new rule, then late growth on one of them after the week was paid.
    play(w, {2, 4, 6, 8, 10, 12})
    assert '方向' in asyncio.run(w.command('makina 羁绊'))
    w.now = cutover + WEEK + DAY + 60
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda _: execute(w, page_name='羁绊'), range(3)))
    bonds = 'SELECT bond,rule_version FROM reward WHERE week=? AND bond>0 ORDER BY id'
    first = query(w, bonds, cutover)
    assert len(first) == 1 and first[0][1] == bond_catalog.TABLES[0]['version']
    play(w, {2}, at=cutover + WEEK - 60, high_score=970000, best_score_rank=5, full_combo_cnt=1, crown='gold')
    assert sum(row[0] for row in query(w, bonds, cutover)) == 4
    asyncio.run(w.command('makina 结算'))
    assert sum(row[0] for row in query(w, bonds, cutover)) == 4
    assert query(w, gifts) == expected
    # The week before the cutover still pays by its own frozen array and version.
    play(w, {16, 18}, at=cutover - 60, high_score=960000)
    late = query(w, bonds, week)
    assert late and {version for _, version in late} == {w.engine.policy.version}
    assert query(w, 'SELECT bond FROM profile') == [(sum(r[0] for r in query(w, 'SELECT bond FROM reward')),)]
    assert not w.path.exists()


def test_long_challenge_evidence_and_preferred_name(world, monkeypatch):  # noqa: F811
    from taiko_bot.makina import bond_catalog
    from taiko_bot.makina.reward_weeks import WEEK, week_start

    w = world()
    asyncio.run(w.command('makina'))
    w.now += 30 * DAY + 120
    week = week_start(w.now)
    monkeypatch.setattr(bond_catalog, 'SCHEDULE', ((week, bond_catalog.TABLES[0]),))
    play(w, {2}, high_score=905000)
    assert '✓ 练过 3 种方向，或完成长期挑战  长期挑战' in asyncio.run(w.command('makina 羁绊'))
    assert '没有保存' in asyncio.run(w.command('makina 称呼 小夏'))
    opening(w, week - 8 * WEEK, bond=8)
    assert '记住啦' in asyncio.run(w.command('makina 称呼 小夏'))
    assert '记住啦' in asyncio.run(w.command('makina 称呼 阿夏'))
    assert query(w, "SELECT value FROM makina_setting WHERE name='nickname'") == [('阿夏',)]
    assert '阿夏' in asyncio.run(w.command('makina 羁绊'))
    assert '恢复成默认' in asyncio.run(w.command('makina 称呼 默认'))
    assert not query(w, "SELECT value FROM makina_setting WHERE name='nickname'")
    assert '怎么称呼你' in asyncio.run(w.command('makina 故事 3'))
    assert '已读' in asyncio.run(w.command('makina 故事'))
    assert '成长礼物' in asyncio.run(w.command('makina 成长礼物'))
    w.now = week + WEEK + DAY + 60
    asyncio.run(w.command('makina 结算'))
    assert query(w, 'SELECT SUM(bond) FROM reward WHERE week=?', week) == [(2,)]
