"""Independent redelivery probes with real state and simulated confirmed or timed-out transport."""
import json
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_r2c_delivery as transport
from taiko_bot.makina import delivery_retry, visits
from taiko_store.publication import PublicationStore


class Redelivery(unittest.TestCase):
    setUp = transport.Transport.setUp
    rows = transport.Transport.rows
    deliver = transport.Transport.deliver
    ask = transport.Transport.ask
    ready = transport.Transport.ready

    @staticmethod
    async def timeout(reply, verify):
        verify()
        raise TimeoutError('synthetic unknown transport outcome')

    def test_old_confirmation_must_not_send_a_different_new_preview(self):
        self.ready()
        self.w.practice(2, 3, high_score=949000, full_combo_cnt=1)
        self.ask('makina 结算')
        first = self.ask('makina 分享 回忆 1')
        self.assertIsNotNone(first.card)
        with self.assertRaises(TimeoutError):
            self.ask('makina 确认分享', key='old', receive=self.timeout)
        self.assertIn('这次不分享', self.ask('makina 取消分享').text)
        second = self.ask('makina 分享 回忆 2')
        self.assertIsNotNone(second.card)
        self.assertNotEqual(first.screen.feature.card, second.screen.feature.card)
        self.assertIsNone(self.ask('makina 确认分享', key='old'))
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='确认分享'"))
        approved = self.ask('makina 确认分享', key='fresh')
        self.assertEqual(approved.screen.feature.card, second.screen.feature.card)

    def test_chat_change_separates_message_ids_but_cannot_authorize_a_preview(self):
        self.ready()
        first = self.ask('makina 分享 回忆 1', room='A')
        denied = self.ask('makina 确认分享', room='B', key='same')
        self.assertIsNone(denied.card)
        approved = self.ask('makina 确认分享', room='A', key='same')
        self.assertEqual(approved.screen.feature.card, first.screen.feature.card)
        self.assertIsNone(self.ask('makina 确认分享', room='A', key='same'))

    def test_same_message_id_in_different_guild_or_channel_must_not_suppress_another_action(self):
        events = [SimpleNamespace(id='same', guild_id=guild, channel_id=channel)
                  for guild, channel in (('u', 'one'), ('u', 'two'), ('v', 'one'))]
        keys = [visits.platform_key(event, self.w.fx.actor, 'makina 收藏回忆 1') for event in events]
        self.assertEqual(len(set(keys)), len(events))
        self.assertEqual(keys[0], visits.platform_key(events[0], self.w.fx.actor, 'makina 收藏回忆 1'))

    def test_zero_message_id_is_an_identifiable_delivery(self):
        def key(event):
            return visits.platform_key(event, self.w.fx.actor, 'makina')

        zero = key(SimpleNamespace(message_id=0, group_id=11))
        self.assertTrue(zero)
        self.assertEqual(zero, key(SimpleNamespace(message_id=0, group_id=11)))
        self.assertNotEqual(zero, key(SimpleNamespace(message_id=1, group_id=11)))
        self.assertFalse(key(SimpleNamespace(group_id=11)))

    def test_timed_out_quote_cannot_overwrite_the_next_purchase_request(self):
        self.ready()
        self.w.practice(*range(1, 14), high_score=949000, best_score_rank=6, full_combo_cnt=1)
        self.ask('makina 结算')
        self.assertGreaterEqual(self.rows("SELECT sand FROM profile")[0][0], 80)
        with self.assertRaises(TimeoutError):
            self.ask('makina 商品 1', key='old-price', receive=self.timeout)
        self.ask('makina 商品 2', key='new-price')
        before = self.rows('SELECT item_id,price FROM purchase_quote')
        self.assertEqual(before, [('rhythm_roamer', 80)])
        self.assertIsNone(self.ask('makina 商品 1', key='old-price'))
        self.assertEqual(self.rows('SELECT item_id,price FROM purchase_quote'), before)
        self.ask('makina 兑换 2')
        self.assertEqual(self.rows('SELECT item_id,price FROM purchase'), before)

    def switch(self):
        w, guest = self.w, '20002'
        store = PublicationStore(w.fx.userdata, guest)
        with store.exclusive():
            current = dict(w.fx.current, _meta=dict(w.fx.current['_meta'], source_account=guest))
            store.commit({'current': json.dumps(current).encode()})
        w.fx.state.records = [(2, w.fx.actor, guest, 1, 1, w.fx.source, 0)]
        self.assertIn('习惯提示已打开', self.ask('makina 习惯提示').text)

    def switch_and_retry(self):
        state = "SELECT player,value FROM makina_setting WHERE name='habits' ORDER BY player"
        self.assertEqual(self.rows(state), [('10001', 'off')])
        self.switch()
        self.assertFalse(bool(self.ask('makina 习惯提示 关', key='old-user')))
        self.assertEqual(self.rows(state), [('10001', 'off')])
        self.assertIn('习惯提示已关闭', self.ask('makina 习惯提示 关', key='fresh-user').text)
        self.assertEqual(self.rows(state), [('10001', 'off'), ('20002', 'off')])

    def test_confirmed_action_redelivery_cannot_modify_a_newly_selected_player(self):
        self.ready()
        self.ask('makina 习惯提示 关', key='old-user')
        self.switch_and_retry()

    def test_unconfirmed_action_redelivery_cannot_modify_a_newly_selected_player(self):
        self.ready()
        with self.assertRaises(TimeoutError):
            self.ask('makina 习惯提示 关', key='old-user', receive=self.timeout)
        self.switch_and_retry()

    def test_unbound_state_change_stays_refused_after_the_actor_is_bound(self):
        from taiko_bot.makina.native import NativeReadError
        self.ready()
        previous = self.w.fx.state.records
        self.w.fx.state.records = []
        for attempt in range(2):
            with self.assertRaises(NativeReadError):
                self.ask('makina 习惯提示 关', key='message-before-binding')
        rows = self.rows('SELECT operation_id FROM makina_refused')
        self.assertEqual(len(rows), 1)
        self.assertRegex(rows[0][0], r'^[0-9a-f-]{36}$')
        self.assertEqual(self.rows('SELECT player FROM player'), [(self.w.fx.player,)])
        self.w.fx.state.records = previous
        self.assertIsNone(self.ask('makina 习惯提示 关', key='message-before-binding'))
        self.assertIn('习惯提示已打开', self.ask('makina 习惯提示').text)
        self.assertIn('习惯提示已关闭', self.ask('makina 习惯提示 关', key='after-binding').text)

    def test_a_maintenance_notice_is_not_replaced_by_a_private_view_on_retry(self):
        from taiko_bot.makina.request_identity import refuse
        self.ready()
        event = SimpleNamespace(group_openid='A', id='maintenance')
        refuse(self.w.engine.ledger, visits.platform_key(event, self.w.fx.actor, 'makina'))
        self.assertIsNone(self.ask('makina', key='maintenance'))
        self.assertIsNotNone(self.ask('makina', key='new-request'))
        self.assertIsNotNone(self.ask('makina', key='maintenance', room='B'))

    def test_cancel_during_preview_upload_is_checked_before_send(self):
        self.ready()

        async def before_send(reply, verify):
            self.assertIsNotNone(reply.card)
            with transport.worker():
                cancelled = await self.deliver('makina 取消分享')
            self.assertIn('这次不分享', cancelled.text)
            verify()

        with self.assertRaisesRegex(ValueError, '分享预览'):
            self.ask('makina 分享 回忆 1', receive=before_send)
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='分享'"))

    def test_confirmed_message_not_sent_again_while_receipt_storage_is_down(self):
        self.ready()
        deliveries = []

        async def acknowledge(reply, verify):
            verify()
            deliveries.append(reply)

        with patch.object(visits, '_insert', side_effect=sqlite3.OperationalError('busy')), \
                patch.object(delivery_retry, 'defer', return_value=False):
            for _ in range(2):
                try:
                    self.ask('makina', key='one-message', receive=acknowledge)
                except sqlite3.OperationalError:
                    pass
                self.w.now += visits.LEASE + 2
        self.assertEqual(len(deliveries), 1)
        before = self.rows('SELECT COUNT(*) FROM makina_visit')[0][0]
        self.assertIsNone(self.ask('makina', key='one-message'))
        self.assertEqual(self.rows('SELECT COUNT(*) FROM makina_visit')[0][0], before + 1)
