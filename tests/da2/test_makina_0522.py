"""Run-only principal revisions and edition receipts on a disposable growth 11 database."""
import asyncio
import os
from uuid import uuid4

import pytest
from test_growth_postgres import db, world, _reject_legacy  # noqa: F401
from test_makina_r2c_audit import QQ, begin, bind, publish, sql

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def reply(w, text, *, room='same', bot='test', sent=True, key=None, kind='group'):
    from taiko_bot.makina.service import handle_text
    from qq_roundtrip import WireBot, args, event
    from dataclasses import replace
    wire, received = WireBot(), []
    incoming = event(kind, text, key, QQ.split(':')[1], room)

    async def send(message, verify):
        verify()
        delivery = await wire.deliver(incoming, message, verify)
        received.append(replace(message, keyboard=tuple(wire.keys)))
        return delivery if sent else False

    asyncio.run(handle_text(QQ, text, w.fx.reader, w.engine, None, send_rendered=send,
                            clock=lambda: w.now, **args(incoming, bot)))
    return received[0] if received else None


def pick(reply, label):
    assert label in dict(reply.keyboard), reply.text
    return dict(reply.keyboard)[label]


@pytest.mark.parametrize('source', ('wahlap', 'hiroba'))
def test_switch_back_same_binding_and_revoke_then_restore(world, source):
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    w = begin(world, source)
    bind(w, QQ)

    def change(action, value):
        mutate_bot_binding(QQ, action, value=value, source=source, force_last=True, connection_factory=_reject_legacy)

    change('upsert', '10002')
    change('switch', 1)
    reply(w, 'makina')
    publish(w, 3, score=880000)
    home = reply(w, 'makina')
    assert pick(home, '更新并结算') == 'makina 更新并结算'
    assert not {'taikoupdate', '更新hiroba'}.intersection(dict(home.keyboard).values())

    def offer():
        return pick(reply(w, 'makina 自主练习'), '加入第 1 首')

    old = offer()
    change('switch', 2)
    change('switch', 1)
    assert '失效' in reply(w, old).text
    old = offer()
    change('visibility', 1)
    change('visibility', 0)
    assert '失效' in reply(w, old).text
    valid = offer()
    assert '失效' in reply(w, valid, bot='other').text
    assert '失效' in reply(w, valid, room='other').text
    assert not sql(w, 'SELECT chart FROM practice_checklist')
    assert '加好了' in reply(w, valid).text
    assert sql(w, 'SELECT chart FROM practice_checklist') == [('song:3:course:4',)]
    assert '失效' in reply(w, valid).text


def test_trade_revision_ack_and_restart(world):
    from experience_wardrobe import savings_more
    from taiko_bot.makina import wardrobe_catalog as shelf
    from taiko_bot.makina.engine import GrowthEngine
    w = begin(world)
    w.now = max(w.now, shelf.THEMES[0].start + 86400)
    savings_more(w)
    bind(w, QQ)
    reply(w, 'makina')
    unconfirmed = reply(w, 'makina 商品 301', sent=False)
    assert '失效' in reply(w, pick(unconfirmed, '确认兑换')).text
    old = reply(w, 'makina 商品 301')
    new = reply(w, 'makina 商品 301')
    assert '失效' in reply(w, pick(old, '确认兑换')).text
    assert '失效' in reply(w, pick(old, '取消兑换')).text
    assert '已取消' in reply(w, pick(new, '取消兑换')).text
    assert not sql(w, 'SELECT * FROM purchase_quote')
    assert '失效' in reply(w, pick(new, '确认兑换')).text
    assert not sql(w, 'SELECT * FROM purchase')
    current = reply(w, 'makina 商品 301')
    w.engine = GrowthEngine(w.engine.ledger.path)
    click = pick(current, '确认兑换')
    assert '失效' not in reply(w, click).text
    assert '失效' in reply(w, click).text
    assert sql(w, 'SELECT COUNT(*) FROM purchase') == [(1,)]


@pytest.mark.parametrize('kind', ('group', 'c2c'))
def test_equal_price_distinct_receipts_and_storage(world, kind):
    from experience_wardrobe import savings_more
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.collection import available_sand
    w = begin(world)
    savings_more(w)
    bind(w, QQ)

    def ask(text, key=None):
        return reply(w, text, kind=kind, key=key)

    def balance():
        with w.engine.ledger.snapshot() as db:
            return available_sand(db, w.fx.player)

    ask('makina')
    initial = balance()
    rewards = sql(w, 'SELECT count(*),sum(sand) FROM reward')
    a = pick(ask('makina 商品 223'), '确认兑换')
    b = pick(ask('makina 商品 241'), '确认兑换')
    assert a == b == 'makina 确认兑换' and a.reference != b.reference
    assert '已失效' in ask(a).text
    assert '没有执行' in ask(str(b)).text
    assert not sql(w, 'SELECT 1 FROM purchase')
    assert balance() == initial
    assert sql(w, 'SELECT item_id,price FROM purchase_quote') == [('frame_gold', 200)]
    assert not sql(w, "SELECT 1 FROM makina_setting WHERE value LIKE ? OR name LIKE ?", '%REFIDX_%', '%REFIDX_%')
    w.engine = GrowthEngine(w.engine.ledger.path)
    assert '兑换成功' in ask(b, 'once').text
    assert ask(b, 'once') is None
    assert '已失效' in ask(b).text
    assert balance() == initial - 200
    assert sql(w, 'SELECT item_id,price FROM purchase') == [('frame_gold', 200)]
    assert sql(w, "SELECT item_id FROM inventory_entitlement WHERE item_id IN ('frame_gold','palette_tea')") == [
        ('frame_gold',)]
    assert sql(w, 'SELECT count(*),sum(sand) FROM reward') == rewards


@pytest.mark.parametrize('kind', ('group', 'c2c'))
def test_shelf_to_preview_and_equipment(world, kind):
    from experience_wardrobe import savings_more
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.release_calendar import ANCHOR
    w = begin(world)
    w.now = max(w.now, ANCHOR + 1200)
    savings_more(w)
    bind(w, QQ)

    def ask(command):
        return reply(w, command, kind=kind)

    ask('makina')
    rewards = sql(w, 'SELECT count(*),sum(sand) FROM reward')
    shop = ask('makina 商店 配色')
    first, second = shop.keyboard[:2]
    assert not hasattr(first[1], 'reference') and first[1] != second[1]
    next_page = ask(pick(shop, '下一页'))
    for label, command in (first, second, next_page.keyboard[0], first):
        assert command == 'makina 试穿 ' + label.removeprefix('试穿')
        preview = ask(command)
        assert preview.screen.feature.piece.name == label.removeprefix('试穿')
        assert not sql(w, 'SELECT * FROM purchase_quote')
    current = preview.screen.feature.piece.art
    quote = ask(pick(preview, '核对价格'))
    w.engine = GrowthEngine(w.engine.ledger.path)
    purchased = ask(pick(quote, '确认兑换'))
    dressed = ask(pick(purchased, '换上'))
    assert sql(w, 'SELECT item_id FROM equipped_item') == [(current,)]
    closet = ask(pick(dressed, '卸下配色'))
    assert pick(closet, '称号') == 'makina 称号'
    assert not sql(w, 'SELECT * FROM equipped_item')
    assert sql(w, 'SELECT count(*),sum(sand) FROM reward') == rewards
    assert sql(w, 'SELECT item_id FROM purchase') == [(current,)]


@pytest.mark.parametrize('source,kind', [('wahlap', 'group'), ('hiroba', 'c2c')])
def test_weekly_letter_is_unread_until_delivered_in_postgres(world, source, kind):
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = begin(world, source)
    bind(w, QQ)
    w.now = ANCHOR + WEEK - 1
    home = reply(w, 'makina', kind=kind)
    assert pick(home, '回忆相册') == 'makina 回忆相册'
    w.now += 1
    home = reply(w, 'makina 主页', kind=kind)
    command = pick(home, '新回信')
    assert command == 'makina 新回信'
    assert not sql(w, "SELECT start_at FROM makina_review WHERE kind='week' AND start_at=?", ANCHOR)
    reply(w, command, kind=kind, sent=False)
    assert pick(reply(w, 'makina 主页', kind=kind), '新回信') == command
    letter = reply(w, command, kind=kind)
    assert '12月28日 至 1月3日' in letter.text
    assert pick(reply(w, 'makina 主页', kind=kind), '回忆相册') == 'makina 回忆相册'
