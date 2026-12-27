"""Run-only principal revisions and edition receipts on a disposable growth 11 database."""
import asyncio
import os
from uuid import uuid4

import pytest
from test_growth_postgres import db, world, _reject_legacy  # noqa: F401
from test_makina_r2c_audit import QQ, begin, bind, publish, sql

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def reply(w, text, *, room='same', bot='test', sent=True, key=None):
    from taiko_bot.makina.service import handle_text
    received = []

    async def send(message, verify):
        verify()
        received.append(message)
        return sent

    asyncio.run(handle_text(QQ, text, w.fx.reader, w.engine, None, send_rendered=send,
                            clock=lambda: w.now, request_key=key or uuid4().hex,
                            conversation=room, qq_buttons=True, bot_id=bot))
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
    assert ('taikoupdate' if source == 'wahlap' else '更新hiroba') in dict(home.keyboard).values()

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
