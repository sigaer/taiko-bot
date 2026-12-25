"""Personal memories, album pages, favourites and sharing written through the PostgreSQL ledger."""
import asyncio
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401 - reuse the isolated business fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def test_keepsakes_from_practice_to_a_confirmed_share(world):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import keepsakes, memories, sharing

    w = world()

    def play(score, song=2, days=0, **extra):
        w.now += 120 + days * 86400
        row = w.rows[song - 1]
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=score, update_datetime=iso(w.now - 20), **extra)
        w.publish(w.now - 5)
        return send('makina 结算')

    def send(command):
        return asyncio.run(w.command(command))

    def cards():
        with w.engine.ledger.snapshot() as tx:
            return keepsakes.latest(tx, w.fx.player, 99)

    send('makina')
    assert '新收下 1 张' in play(945000)
    first, = cards()
    assert (first.kind, first.number, first.revision, first.occurred_at) == ('first', 1, 1, w.now - 20)
    play(860000, song=8, full_combo_cnt=1)
    for score in (840000, 860000, 880000):
        play(score, song=10)
    play(905000, song=10)
    assert {card.kind for card in cards()} >= {'first', 'combo', 'goal'}
    before = cards()
    assert '新收下' not in send('makina 结算')
    assert cards() == before
    assert '第 1/1 页' in send('makina 个人回忆 突破')
    assert '「重逢」里还没有回忆' in send('makina 个人回忆 重逢')
    assert '放进收藏' in send('makina 收藏回忆 1') and '已经在收藏里' in send('makina 收藏回忆 1')
    assert '共 1 张' in send('makina 个人回忆 收藏')
    assert '已移出收藏' in send('makina 取消收藏 1')
    assert '分享预览' in send('makina 分享 回忆 1')
    assert '第一次一起练习' in send('makina 确认分享')
    assert '这次不分享' in send('makina 取消分享')
    assert '没有等待确认' in send('makina 确认分享')
    w.now += 366 * 86400
    w.publish(w.now - 5)
    send('makina 结算')
    assert {card.key for card in cards()} >= {'met/30', 'met/100', 'year/1'}
    with w.engine.ledger.snapshot() as tx:
        assert keepsakes.representative(tx, w.fx.player, 0, w.now, 3)
        assert sharing._pending(tx, w.fx.player) is None
        album = {row[0] for row in memories.album(tx, w.fx.player)}
    assert album >= {'goal', 'gold', 'met30', 'met100', 'year1', 'favorite', 'share'}
    # Rebuilding an older history in slices, with the same rows and constraints.
    with w.engine.ledger.transaction() as tx:
        tx.execute('DELETE FROM personal_memory WHERE player=?', (w.fx.player,))
        tx.execute('DELETE FROM makina_setting WHERE player=?', (w.fx.player,))
    w.now += 7 * 86400
    w.publish(w.now - 5)
    send('makina 结算')
    send('makina 整理回忆')
    assert {card.key for card in cards()} >= {card.key for card in before}
    assert not w.path.exists()
