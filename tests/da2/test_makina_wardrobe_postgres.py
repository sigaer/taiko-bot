"""A set purchase under real PostgreSQL concurrency, through the same engine entry point as the bot."""
from concurrent.futures import ThreadPoolExecutor
import os

import pytest
from test_growth_postgres import db, execute, world  # noqa: F401 - reuse the isolated business fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def test_set_purchase_goal_and_slots(world):  # noqa: F811
    from experience_wardrobe import savings_more
    from taiko_bot.makina import collection, wardrobe
    from taiko_bot.makina import wardrobe_catalog as shelf
    from taiko_bot.makina.presentation.theme import ThemeDisplay
    from taiko_bot.makina.qq import parse

    w = world()
    w.now = max(w.now, shelf.THEMES[0].start + 86400)

    def do(text):
        command = parse('makina ' + text)
        return execute(w, verb=command.verb, mission_id=command.number, page_name=command.page_name,
                       preference=command.preference, command=command)

    execute(w)
    savings_more(w)
    before = do('商店 装扮')['available_sand']
    assert do('收藏目标 300')['collection_outcome'] == 'goal_saved'
    assert do('收藏目标 304')['feature']['goal'].number == 304
    assert do('商品 303')['collection_outcome'] == 'confirm'
    assert do('兑换 303')['collection_outcome'] == 'purchased'
    assert do('商品 300')['collection_outcome'] == 'confirm'

    def attempt(_):
        with w.engine.ledger.transaction() as tx:
            return collection.act(tx, w.fx.player, 'purchase', 300, w.now)
    with ThreadPoolExecutor(4) as pool:
        outcomes = list(pool.map(attempt, range(8)))
    assert (outcomes.count('purchased'), outcomes.count('owned')) == (1, 7)
    state = do('装备 300')
    assert state['collection_outcome'] == 'worn' and state['available_sand'] == before - 2040
    assert state['theme'] == ThemeDisplay('winter_palette', 'winter_background', 'winter_frame', '', 'winter_outfit')
    assert do('卸下 边框')['theme'].frame == ''
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT count(*),SUM(price) FROM purchase').fetchone() == (6, 2040)
        assert wardrobe.recent_income(tx, w.fx.player, w.now) is None
    assert do('取消收藏目标')['feature']['goal'] is None
