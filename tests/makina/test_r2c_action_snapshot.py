"""An action receipt must describe its own commit, even with same-second writers."""
import asyncio
from contextlib import contextmanager
import re
import unittest
from unittest.mock import patch

from experience import iso
from test_r2c_delivery import worker
from taiko_bot.makina import service
from taiko_bot.makina.release_calendar import ANCHOR


def submit(w, text, key, room='first'):
    sent = []

    async def receive(reply, verify):
        verify()
        sent.append(reply)

    assert asyncio.run(service.handle_text(
        w.fx.actor, 'makina ' + text, w.fx.reader, w.engine, None, send_rendered=receive,
        request_key=key, conversation=room, clock=lambda: w.now))
    assert len(sent) <= 1
    return sent[0] if sent else None


def interleave(w, key, first, *following):
    ledger = w.engine.ledger
    transaction = ledger.transaction
    later = []

    @contextmanager
    def after_commit(**options):
        with transaction(**options) as tx:
            yield tx
        if not later and not options.get('receipt'):
            with worker(), patch.object(ledger, 'transaction', transaction):
                for i, command in enumerate(following):
                    later.append(submit(w, command, f'{key}-other-{i}', room='second'))

    with patch.object(ledger, 'transaction', after_commit):
        original = submit(w, first, key)
    assert original and len(later) == len(following) and all(later), (first, following)
    assert submit(w, first, key) is None
    return original, later[-1]


def prepare(w):
    w.now += 300
    for row in w.rows[:2]:
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=923500, update_datetime=iso(w.now - 12))
    w.publish(w.now - 5)
    submit(w, '结算', 'begin')
    card = submit(w, '个人回忆', 'cards').controls[0][1].split(' ~')[0]
    assert card.startswith('makina 回忆卡 ')
    choices = submit(w, '自主练习', 'choices')
    names = re.findall(r'第 [12] 首\n(合成曲 \d+) ·', choices.text)
    plays = [button.split(' ~')[0].removeprefix('makina ') for label, button in choices.controls
             if label in ('加入第 1 首', '加入第 2 首')]
    assert len(plays) == len(names) == 2 and names[0] != names[1]
    return card.split()[-1], names, plays


def check_actions(w):
    number, names, plays = prepare(w)
    checks = []

    def check(reply, text, label=None, command=None):
        checks.append((text, text in reply.text, reply.text[:120]))
        controls = {k: v.split(' ~')[0] for k, v in reply.controls}
        if label:
            checks.append((label, label in controls, controls))
        if command:
            checks.append((command, controls.get(label) == 'makina ' + command, controls))

    a, b = interleave(w, 'quote', '商品 221', '兑换 221')
    check(a, '可兑换', '确认兑换', '兑换 221')
    check(b, '兑换成功', '换上', '装备 221')
    a, b = interleave(w, 'wear', '装备 221', '卸下 配色')
    check(a, '使用中', '卸下配色', '卸下 配色')
    check(b, '配色\n原来的样子')
    a, b = interleave(w, 'reset', '卸下 全部', '装备 221')
    check(a, '配色\n原来的样子')
    check(b, '使用中')
    a, b = interleave(w, 'wish', '收藏目标 222', '取消收藏目标')
    check(a, '葡萄鼓面', '核对价格', '商品 222')
    check(b, '还没有选')
    a, b = interleave(w, 'wish-change', '收藏目标 222', '收藏目标 223')
    check(a, '葡萄鼓面', '核对价格', '商品 222')
    check(b, '焙茶午后', '核对价格', '商品 223')
    a, b = interleave(w, 'favorite', '收藏回忆 ' + number, '取消收藏 ' + number)
    check(a, '已收藏', '移出收藏', '取消收藏 ' + number)
    check(b, '已移出收藏', '收藏', '收藏回忆 ' + number)
    a, b = interleave(w, 'remove', plays[0], '移出清单 1')
    check(a, '自选 · 编号 1\n' + names[0] + ' ·')
    check(b, '移出来了')
    a, b = interleave(w, 'reuse', plays[0], '确认清空清单', plays[1])
    check(a, '自选 · 编号 1\n' + names[0] + ' ·')
    check(b, '自选 · 编号 1\n' + names[1] + ' ·')
    a, b = interleave(w, 'habit', '习惯提示 关', '习惯提示 开')
    check(a, '习惯提示已关闭', '打开习惯提示')
    check(b, '习惯提示已打开', '关闭习惯提示')
    a, b = interleave(w, 'focus', '方向 探索', '方向 皇冠')
    check(a, '练习方向 · 探索', '探索（已选）')
    check(b, '练习方向 · 皇冠', '皇冠（已选）')
    a, b = interleave(w, 'intensity', '强度 挑战', '强度 轻松')
    check(a, '练习强度 · 挑战', '挑战（已选）')
    check(b, '练习强度 · 轻松', '轻松（已选）')
    a, b = interleave(w, 'name', '称呼 小夏', '称呼 小春')
    check(a, '现在叫你「小夏」', '恢复默认')
    check(b, '现在叫你「小春」')
    a, b = interleave(w, 'default', '称呼 默认', '称呼 小夏')
    check(a, '现在叫你「你」')
    check(b, '现在叫你「小夏」')
    a, b = interleave(w, 'normalize', '称呼 ＡＢＣ', '称呼 默认')
    check(a, '现在叫你「ABC」', '恢复默认')
    check(b, '现在叫你「你」')
    a, b = interleave(w, 'bundle', '商品 300', '兑换 300')
    check(a, '已有 0/6 件', '确认兑换', '兑换 300')
    check(b, '已有 6/6 件', '整套换上')
    check(a, '可兑换')
    price = re.search(r'可用星砂\n(\d+)', a.text)
    assert price, a.text
    check(b, '还剩 ' + str(int(price[1]) - 2040) + ' 星砂')
    errors = [(wanted, got) for wanted, ok, got in checks if not ok]
    assert not errors, errors
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT count(*) FROM makina_send_intent').fetchone()[0] == 0
        assert not tx.execute("SELECT 1 FROM makina_setting WHERE name='nickname'").fetchone()
    check_rollback(w)


def check_rollback(w):
    """Fail a real query after purchase and retry the very same inbound message."""
    from taiko_bot.makina.collection import available_sand

    quote = submit(w, '商品 222', 'retry-quote')
    assert '可兑换' in quote.text

    def balances(tx):
        return (available_sand(tx, w.fx.player),
                tx.execute('SELECT count(*) FROM purchase').fetchone()[0],
                tx.execute('SELECT count(*) FROM inventory_entitlement').fetchone()[0],
                tx.execute('SELECT count(*) FROM purchase_quote').fetchone()[0])

    with w.engine.ledger.snapshot() as tx:
        before = balances(tx)
    sand, purchases, items, quotes = before
    assert quotes == 1
    after = sand - 160, purchases + 1, items + 1, 0

    def fail(tx, *args, **kwargs):
        assert balances(tx) == after
        tx.execute('SELECT r2c_missing_column FROM purchase')

    with patch.object(w.engine, '_page', fail):
        try:
            submit(w, '兑换 222', 'retry-buy')
        except Exception as error:
            assert 'r2c_missing_column' in str(error), error
        else:
            raise AssertionError('failed query did not abort the action')
    with w.engine.ledger.snapshot() as tx:
        assert balances(tx) == before
        assert not tx.execute('SELECT 1 FROM makina_send_intent').fetchone()
        assert not tx.execute("SELECT 1 FROM makina_visit WHERE request_key='retry-buy'").fetchone()

    render = service.render

    def after_commit(screen):
        with w.engine.ledger.snapshot() as tx:
            assert balances(tx) == after
        return render(screen)

    with patch.object(service, 'render', after_commit):
        assert '兑换成功' in submit(w, '兑换 222', 'retry-buy').text
        assert submit(w, '兑换 222', 'retry-buy') is None
    with w.engine.ledger.snapshot() as tx:
        assert balances(tx) == after
        assert tx.execute("SELECT count(*) FROM makina_visit WHERE request_key='retry-buy'").fetchone()[0] == 1


class Snapshot(unittest.TestCase):
    def test_commit_and_confirmation_match_despite_reordered_sends(self):
        from experience_wardrobe import savings_more
        from test_r2b_bond import Case

        fixture = Case()
        self.addCleanup(fixture.doCleanups)
        w = fixture.world()
        w.now = ANCHOR + 1000
        w.publish(w.now - 10)
        submit(w, '', 'start')
        fixture.give(bond=8)
        savings_more(w, 5000)
        check_actions(w)
