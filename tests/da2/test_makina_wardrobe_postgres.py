"""A set purchase under real PostgreSQL concurrency, through the same engine entry point as the bot."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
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


def test_equipped_in_the_purchase_window_uses_the_actual_set_pieces(world):  # noqa: F811
    from experience_wardrobe import savings_more
    from scripts.makina.visit_metrics import Window
    from scripts.makina.visit_metrics_postgres import read_lab
    from taiko_bot.makina import wardrobe_catalog as shelf
    from taiko_bot.makina.reward_weeks import WEEK

    w = world(self_selected=True)
    start = shelf.THEMES[-1].start
    w.now = start + 600
    execute(w)
    savings_more(w, 16000)

    def ask(command):
        asyncio.run(w.command('makina ' + command))

    def result(week):
        data = read_lab(Window(week, start, start + 5 * WEEK))
        assert w.fx.player not in json.dumps(data)
        assert 'palette' not in json.dumps(data)
        metric = data['metrics']['equipped_14d']
        assert metric['eligible'] == 1
        return metric['hits']

    for theme in shelf.THEMES:
        for item in theme.parts:
            if item.kind != 'title':
                ask(f'商品 {item.number}')
                ask(f'兑换 {item.number}')
    assert result(start) == 0
    w.now += WEEK
    for theme in shelf.THEMES:
        number = theme.bundle.number
        ask(f'商品 {number}')
        ask(f'兑换 {number}')
        ask(f'装备 {number}')
    assert result(start) == 1
    assert result(start + WEEK) == 0
    with w.engine.ledger.snapshot() as tx:
        subjects = [row[0] for row in tx.execute("SELECT subject FROM makina_visit WHERE page='装备' ORDER BY id")]
        assert subjects == ['wear/' + '/'.join(i.id for i in t.parts if i.kind != 'title') for t in shelf.THEMES]
        assert tx.execute('SELECT count(*) FROM purchase').fetchone()[0] == 30
        assert not tx.execute('SELECT * FROM equipped_title').fetchall()
    ask('装备 345')
    assert result(start + WEEK) == 1
    assert not w.path.exists()
