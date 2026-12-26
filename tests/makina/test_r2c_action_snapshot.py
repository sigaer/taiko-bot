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


def interleave(w, key, first, *following, room='second'):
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
                    later.append(submit(w, command, f'{key}-other-{i}', room=room))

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


def while_waiting(w, key, text, intervene):
    """Complete the other request after the first snapshot, before the writer."""
    ledger = w.engine.ledger
    transaction = ledger.transaction
    later = []

    @contextmanager
    def waiting(**options):
        if not later and not options.get('receipt'):
            with worker(), patch.object(ledger, 'transaction', transaction):
                later.append(intervene())
        with transaction(**options) as tx:
            yield tx

    with patch.object(ledger, 'transaction', waiting):
        response = submit(w, text, key)
    assert len(later) == 1 and submit(w, text, key) is None
    return response, later[0]


def check_week_race(w):
    from taiko_bot.makina.release_calendar import WEEK

    w.now = ANCHOR + WEEK - 2

    def new_week():
        w.now += 5
        return submit(w, '方向 皇冠', 'new-week', room='next')

    old, new = while_waiting(w, 'last-week', '方向 探索', new_week)
    assert '练习方向 · 皇冠' in new.text
    with w.engine.ledger.snapshot() as tx:
        assert tuple(tx.execute('SELECT week,evaluated_at FROM practice_sync_cursor').fetchone()) == (
            ANCHOR + WEEK, w.now)
        assert tuple(tx.execute('SELECT practice_focus,preference_updated_at FROM practice_preferences').fetchone()) == (
            '皇冠', w.now)
        assert tx.execute("SELECT count(*) FROM activity WHERE kind='PreferencesUpdated'").fetchone()[0] == 1
        assert not tx.execute("SELECT 1 FROM makina_visit WHERE request_key='last-week'").fetchone()
        assert not tx.execute('SELECT 1 FROM makina_send_intent').fetchone()
    assert old and not old.card and '重新发送' in old.text
    assert '练习方向 · 探索' in submit(w, '方向 探索', 'repeat-this-week').text


def check_typed_shares(w):
    prepare(w)
    for i, action in enumerate(('确认分享', '取消分享')):
        for j, first in enumerate((None, 1, 2)):
            tag = f'typed-{i}-{j}'
            if first is not None:
                original = submit(w, f'分享 回忆 {first}', tag+'-open')
                assert original.card
            answer, replacement = while_waiting(
                w, tag, action, lambda: submit(w, '分享 回忆 2', tag+'-replace'))
            assert replacement.card
            if first:
                assert (original.screen.feature.card == replacement.screen.feature.card) == (first == 2)
            assert answer and not answer.card and '没有等待确认' in answer.text
            fresh = submit(w, '确认分享', tag+'-fresh')
            assert fresh.card and fresh.screen.feature.card == replacement.screen.feature.card
            assert '这次不分享' in submit(w, '取消分享', tag+'-clear').text

    # Same preview, transport was still awaiting its ACK when confirmation
    # was issued. Persist that ACK during the wait for the writer.
    delayed = []
    with patch.object(service, '_record', side_effect=lambda *args: delayed.append(args)):
        preview = submit(w, '分享 回忆 1', 'no-ack-yet')
    assert preview.card and len(delayed) == 1

    def acknowledge():
        ledger, _, *details = delayed[0]
        with w.fx.reader.grant(w.fx.actor, delivery=True) as grant:
            service._record(ledger, grant, *details)

    denied, _ = while_waiting(w, 'too-soon', '确认分享', acknowledge)
    assert denied and not denied.card
    assert submit(w, '确认分享', 'after-ack').card
    with w.engine.ledger.snapshot() as tx:
        keys = {r[0] for r in tx.execute("SELECT request_key FROM makina_visit WHERE subject='shared'")}
        assert keys == {'after-ack', *(f'typed-{i}-{j}-fresh' for i in range(2) for j in range(3))}


def check_previews(w):
    """A preflight refusal sends a status only, never a card or a share receipt."""
    from taiko_bot.makina import sharing

    number, _, _ = prepare(w)
    preview = '分享 回忆 ' + number
    for i, first in enumerate((preview, '确认分享')):
        for j, later in enumerate(('取消分享', preview)):
            key = f'early-preview-{i}-{j}'
            if i:
                assert submit(w, preview, key + '-open').card
            stale, current = interleave(w, key, first, later, room='first')
            assert stale.card is None and not stale.player and '重新预览' in stale.text
            assert '确认分享' not in dict(stale.controls) and '取消分享' not in dict(stale.controls)
            assert '合成曲' not in stale.text
            assert (current.card is not None) == bool(j)
            with w.engine.ledger.snapshot() as tx:
                pending = sharing._pending(tx, w.fx.player)
                if j:
                    assert pending and tx.execute(
                        'SELECT 1 FROM makina_visit WHERE request_key=? AND subject=?',
                        (key + '-other-0', 'preview/' + pending['preview'])).fetchone()
                else:
                    assert pending is None
                assert tx.execute('SELECT subject FROM makina_visit WHERE request_key=?', (key,)).fetchone()[0] == ''

    original = service._prepare

    def replace_preview(*args, **kwargs):
        prepared = original(*args, **kwargs)
        assert prepared.reply.card
        with worker(), patch.object(service, '_prepare', original):
            assert submit(w, preview, 'after-model-open').card
        return prepared

    with patch.object(service, '_prepare', replace_preview):
        replaced = submit(w, '确认分享', 'after-model')
    assert not replaced.card and not replaced.player and '重新预览' in replaced.text
    assert dict(replaced.controls)['返回'].startswith('makina 个人回忆 ~')
    assert submit(w, '确认分享', 'after-model') is None

    def expire(*args, **kwargs):
        prepared = original(*args, **kwargs)
        w.now += sharing.TTL + 1
        return prepared

    with patch.object(service, '_prepare', expire):
        expired = submit(w, '确认分享', 'early-expiry')
    assert not expired.card and '超过 10 分钟' in expired.text
    assert submit(w, '确认分享', 'early-expiry') is None
    first_share = "SELECT occurred_at FROM growth_memory WHERE kind='share'"
    with w.engine.ledger.snapshot() as tx:
        assert not tx.execute("SELECT 1 FROM makina_visit WHERE page='确认分享' AND subject<>''").fetchone()
        assert not tx.execute(first_share).fetchone()
        assert not tx.execute('SELECT 1 FROM makina_send_intent').fetchone()

    # Positive control on the very same rows. The receipt's subject and
    # the permanent album entry have different names.
    w.now += 60
    fresh = submit(w, preview, 'fresh-preview')
    confirm = dict(fresh.controls)['确认分享'].removeprefix('makina ')
    sent = submit(w, confirm, 'fresh-confirm')
    assert sent.card and sent.screen.feature.card == fresh.screen.feature.card
    assert submit(w, confirm, 'fresh-confirm') is None
    with w.engine.ledger.snapshot() as tx:
        assert [r[0] for r in tx.execute(first_share)] == [w.now]
        assert [r[0] for r in tx.execute("SELECT request_key FROM makina_visit WHERE subject='shared'")] == [
            'fresh-confirm']
        assert not tx.execute('SELECT 1 FROM makina_send_intent').fetchone()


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
    def start(self):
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
        return w

    def test_commit_and_confirmation_match_despite_reordered_sends(self):
        check_actions(self.start())

    def test_share_invalidated_before_transport_sends_only_a_status(self):
        check_previews(self.start())

    def test_typed_share_cannot_follow_another_preview_during_a_lock_wait(self):
        check_typed_shares(self.start())

    def test_waiting_writer_cannot_reopen_last_week(self):
        check_week_race(self.start())

    def test_revocation_blocks_even_the_replacement_notice(self):
        from taiko_bot.makina import sharing
        from taiko_bot.makina.native import NativeReadError

        w = self.start()
        number, _, _ = prepare(w)
        assert submit(w, '分享 回忆 ' + number, 'open').card
        called = []

        def revoke(*args):
            w.fx.state.virtual = True
            raise sharing.PreviewChanged('share_changed')

        async def receive(reply, verify):
            called.append(reply)

        with patch.object(sharing, 'verify_share', revoke), self.assertRaises(NativeReadError):
            asyncio.run(service.handle_text(
                w.fx.actor, 'makina 确认分享', w.fx.reader, w.engine, None, send_rendered=receive,
                request_key='no-notice', conversation='first', clock=lambda: w.now))
        self.assertFalse(called)
        with w.engine.ledger.snapshot() as tx:
            self.assertFalse(tx.execute("SELECT 1 FROM makina_visit WHERE page='确认分享'").fetchone())
