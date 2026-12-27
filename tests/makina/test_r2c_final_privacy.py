"""Group replies, rebinding, keyboard actions and anonymous images. Synthetic authority only."""
import asyncio
from hashlib import sha256
import os
import tempfile
import unittest

from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, MessageSegment
from nonebot.adapters.qq.event import GroupAtMessageCreateEvent
from nonebot.adapters.qq.models.qq import GroupMentionEveryone, GroupMentionUser

from experience_r2c_world import Studio
import test_r2c_delivery as transport
import test_r2c_transport_audit as adapter
from taiko_bot.makina.collection import available_sand
from taiko_bot.makina.native import NativeReadError
from taiko_bot.makina.presentation.image import available_font, render_text_image
from test_r2c_commands import actions
from legacy_buttons import old_actions


class FinalPrivacy(unittest.TestCase):
    deliver = transport.Transport.deliver
    ask = transport.Transport.ask
    rows = transport.Transport.rows

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.w = Studio(folder.name, '合成访客')
        fx = self.w.fx
        fx.actor = 'qq_official:album_owner'
        fx.state.records = [(1, fx.actor, fx.player, 1, 1, fx.source, 0)]
        self.seq = 0

    def ready(self):
        self.ask()
        self.w.play((13,), score=846000)
        self.ask('makina 结算')

    def test_refused_album_before_binding_does_not_become_a_private_reply_after_binding(self):
        self.ready()
        state = self.w.fx.state
        bindings, state.records = state.records, []
        commands = ('makina 个人回忆', 'makina 结算', 'makina 回信')
        for index, command in enumerate(commands):
            with self.assertRaises(NativeReadError):
                self.ask(command, key=f'unbound-{index}')
        state.records = bindings
        for index, command in enumerate(commands):
            with self.subTest(command=command):
                self.assertIsNone(self.ask(command, key=f'unbound-{index}'))
                fresh = self.ask(command, key=f'after-binding-{index}')
                self.assertEqual(fresh.player, self.w.alias)
                if index == 0:
                    self.assertIn('逆风纸飞机', fresh.text)

    def select_second(self):
        w = self.w
        w.fx.player, w.alias = '20002', '另一位合成玩家'
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
        w.now += 120
        w.publish(w.now - 5)
        self.ask()
        w.play((14,), score=871000)
        self.ask('makina 结算')
        self.assertIn('窗外有只猫', self.ask('makina 回忆卡 1').text)

    def add_first(self):
        latest = self.ask('makina 自主练习')
        self.ask(dict(actions(latest))['加入第 1 首'])

    def assert_expired(self, reply):
        self.assertIn('失效', reply.text)
        self.assertIsNone(reply.card)
        self.assertEqual(reply.player, '')
        for private in (self.w.alias, self.w.fx.actor, self.w.fx.player, '逆风纸飞机', '窗外有只猫'):
            self.assertNotIn(private, repr(reply))

    def test_rebinding_the_same_account_requires_a_new_album_button(self):
        self.ready()
        old = old_actions(self.w, self.ask('makina 个人回忆'))['回忆 1']
        fx = self.w.fx
        fx.state.records = [(2, *fx.state.records[0][1:])]
        self.assert_expired(self.ask(old, key='old-button'))
        self.assertIsNone(self.ask(old, key='old-button'))
        new = old_actions(self.w, self.ask('makina 个人回忆'))['回忆 1']
        self.assertIn('逆风纸飞机', self.ask(new).text)

    def test_button_context_cannot_be_reused_for_another_numbered_command(self):
        self.ready()
        card = self.ask('makina 回忆卡 1')
        favorite = old_actions(self.w, card)['收藏']
        self.assertTrue(favorite.startswith('makina 收藏回忆 1 '))
        self.assert_expired(self.ask(favorite.replace('收藏回忆 1', '收藏回忆 2')))
        self.assert_expired(self.ask(favorite.replace('收藏回忆', '分享 回忆')))
        self.assertFalse(self.rows("SELECT 1 FROM makina_setting WHERE name='share'"))
        self.assertFalse(self.rows('SELECT 1 FROM personal_memory WHERE favorite_at IS NOT NULL'))
        self.ask(favorite)
        self.assertEqual(self.rows('SELECT number FROM personal_memory WHERE favorite_at IS NOT NULL'), [(1,)])

    def test_previous_account_clear_does_not_remove_another_checklist(self):
        self.ready()
        self.add_first()
        old = self.ask('makina 清空清单')
        button = old_actions(self.w, old)['确认清空']
        self.select_second()
        self.add_first()
        query = 'SELECT player,chart FROM practice_checklist ORDER BY player'
        before = self.rows(query)
        self.assertEqual(len(before), 2)
        self.assert_expired(self.ask(button))
        self.assertEqual(self.rows(query), before)
        self.ask(old_actions(self.w, self.ask('makina 清空清单'))['确认清空'])
        self.assertEqual(self.rows(query), before[:1])

    def test_confirm_clear_is_only_for_the_list_that_was_reviewed(self):
        self.ready()
        self.add_first()
        old = old_actions(self.w, self.ask('makina 清空清单'))['确认清空']
        self.w.play((14,), score=871000)
        self.ask('makina 结算')
        self.add_first()
        query = 'SELECT chart FROM practice_checklist ORDER BY chart'
        before = self.rows(query)
        self.assertEqual(before, [('song:13:course:4',), ('song:14:course:4',)])
        self.assert_expired(self.ask(old))
        self.assertEqual(self.rows(query), before)
        self.ask(old_actions(self.w, self.ask('makina 清空清单'))['确认清空'])
        self.assertFalse(self.rows(query))

    def test_list_reusing_a_number_cannot_redirect_an_old_move_button(self):
        self.ready()
        self.add_first()
        query = 'SELECT chart FROM practice_checklist ORDER BY position'
        for number in (14, 15):
            self.w.play((number,), score=871000)
            self.ask('makina 结算')
            self.add_first()
            button = old_actions(self.w, self.ask('makina 清单'))['先练编号 2']
            if number == 14:
                original = button
                self.ask('makina 移出清单 2')
        before = self.rows(query)
        self.assertEqual(before, [('song:13:course:4',), ('song:15:course:4',)])
        self.assert_expired(self.ask(original))
        self.assertEqual(self.rows(query), before)
        self.ask(button)
        self.assertEqual(self.rows(query), before[::-1])

    def test_qq_clear_button_requires_the_original_member_and_group(self):
        self.ready()
        self.add_first()
        fx = self.w.fx
        fx.state.records.append((2, 'qq_official:another_member', *fx.state.records[0][2:]))
        bot = adapter._OfficialBot()
        with adapter._registered(self.w) as dispatch:
            def press(actor, group, text, key):
                event = adapter._event('group', openid=actor, user=actor, group=group, text=text, key=key)
                asyncio.run(dispatch(bot, event))

            press('album_owner', 'A', 'makina 清空清单', 'start')
            packet = bot.sent[-1][2]
            button = dict(adapter._controls(packet))['确认清空']
            self.assertRegex(button, r'^makina 清单第[0-9]+版 确认清空清单$')
            for row in packet['keyboard'].content.rows:
                for item in row.buttons:
                    self.assertNotIn('~', item.action.unsupport_tips)
            query = 'SELECT player,chart FROM practice_checklist'
            before = self.rows(query)
            self.assertTrue(before)
            for actor, room in (('another_member', 'A'), ('album_owner', 'B')):
                press(actor, room, button, 'elsewhere')
                self.assertEqual(self.rows(query), before)
            press('album_owner', 'A', button, 'authorized')
            self.assertFalse(self.rows(query))

    def test_qq_missing_message_id_never_produces_reusable_account_controls(self):
        self.ready()
        bot = adapter._OfficialBot()
        with adapter._registered(self.w) as dispatch:
            def press(text, key):
                event = adapter._event('group', openid='album_owner', user='album_owner', text=text, key=key)
                asyncio.run(dispatch(bot, event))

            press('makina 回忆卡 1', '')
            self.assertEqual(len(bot.sent), 0)
            self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='回忆卡'"))
            press('makina 回忆卡 1', 'new')
            button = dict(adapter._controls(bot.sent[-1][2]))['分享预览']
            self.assertRegex(button, r'^makina 回忆册第[0-9]+页 预览回忆$')
            press(button, '')
            self.assertEqual(len(bot.sent), 1)
            self.assertFalse(self.rows("SELECT 1 FROM makina_setting WHERE name='share'"))
            press(button, 'valid')
            self.assertIn('确认分享', dict(adapter._controls(bot.sent[-1][2])))

    def test_previous_account_preview_button_cannot_publish_a_different_memory_to_this_group(self):
        self.ready()
        old = self.ask('makina 回忆卡 1')
        button = old_actions(self.w, old)['分享预览']
        self.select_second()
        preview = self.ask(button)
        self.assert_expired(preview)
        self.assertFalse(self.rows("SELECT 1 FROM makina_setting WHERE name='share'"))
        current = self.ask('makina 回忆卡 1')
        self.assertIn('窗外有只猫', self.ask(dict(actions(current))['分享预览']).text)

    def test_onebot_does_not_answer_album_requests_addressed_to_someone_else(self):
        self.ready()
        fx = self.w.fx
        fx.state.records.append((2, 'onebot_v11:100000', *fx.state.records[0][2:]))
        bot = adapter.InProcessBot()
        with adapter._registered(self.w) as dispatch:
            def ask(key, *targets, sender=100000, transport=1):
                msg = Message('makina 个人回忆 ')
                for target in targets:
                    msg.append(MessageSegment.at(target))
                event = GroupMessageEvent(time=self.w.now, self_id=transport, post_type='message', user_id=100000,
                                          message_type='group', sub_type='normal', message=msg, message_id=key,
                                          raw_message=str(msg), font=0, sender=dict(user_id=sender), group_id=777)
                asyncio.run(dispatch(bot, event))

            for key, targets in enumerate((('24680',), ('all',), ('1', '24680'), ('24680', '1')), start=101):
                ask(key, *targets)
                self.assertEqual(len(bot.sent), 0)
            ask(120, '1', sender=222222)
            ask(121, '2', transport=2)
            ask(122, '')
            self.assertEqual(bot.sent, [])
            self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='个人回忆'"))
            for _ in range(2):
                ask(0, '1')
            self.assertEqual(len(bot.sent), 1)
            self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE page='个人回忆'"), [(1,)])

    def test_qq_group_ignores_album_request_mentioning_someone_else_or_everyone(self):
        self.ready()
        other = GroupMentionUser(scope='single', bot=False, id='third', is_you=False,
                                 member_openid='third', username='合成群友')
        me = GroupMentionUser(scope='single', bot=True, id='ours', is_you=True,
                              member_openid='ours', username='合成机器人')
        everyone = GroupMentionEveryone(scope='all', is_you=True, username='全体成员')
        bot = adapter._OfficialBot()
        with adapter._registered(self.w) as dispatch:
            def press(key, mentions, suffix):
                event = GroupAtMessageCreateEvent(
                    id=key, content='makina 个人回忆 ' + suffix, timestamp='2027-01-11T08:00:00+08:00',
                    group_id='local', group_openid='room', mentions=mentions,
                    author=dict(id='album_owner', member_openid='album_owner', bot=False, member_role='member'))
                asyncio.run(dispatch(bot, event))

            # GroupMentionEveryone has is_you=True. Some forms are absent
            # from plain text and even from the parsed message segments.
            blocked = (([other], ''), ([everyone], ''), ([me, other], '<@ours> <@third>'),
                       ([], '<@third>'), ([], '<@all>'), ([], '@everyone'),
                       ([], '<qqbot-at-everyone />'), ([], '<qqbot-at-user id="third" />'))
            for key, (mentions, suffix) in enumerate(blocked):
                with self.subTest(key=key, suffix=suffix):
                    before = len(bot.sent)
                    press(str(key), mentions, suffix)
                    self.assertEqual(len(bot.sent), before)
            self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='个人回忆'"))
            press('self', [me], '<@ours>')
            press('ok', [], '')
            self.assertEqual(len(bot.sent), 2)

    def earn_sand(self):
        self.w.play(range(1, 13), score=950000, combo=True)
        self.ask('makina 结算')
        self.assertGreaterEqual(self.balance(), 80)

    def balance(self):
        with self.w.engine.ledger.snapshot() as conn:
            return available_sand(conn, self.w.fx.player)

    def test_old_purchase_is_not_a_confirmation_of_a_new_quote_for_the_same_number(self):
        self.ready()
        self.earn_sand()
        button = old_actions(self.w, self.ask('makina 商品 2'))['确认兑换']
        self.ask('makina 商品 2')
        before = self.balance()
        self.assert_expired(self.ask(button, key='old-quote'))
        self.assertIsNone(self.ask(button, key='old-quote'))
        self.assertFalse(self.rows('SELECT * FROM purchase'))
        self.assertEqual(self.balance(), before)
        self.ask('makina 兑换 2', key='typed')
        self.assertIsNone(self.ask('makina 兑换 2', key='typed'))
        self.assertEqual(self.balance(), before - 80)

    def test_previous_account_quote_cannot_spend_another_players_sand(self):
        self.ready()
        self.earn_sand()
        old = self.ask('makina 商品 2')
        button = old_actions(self.w, old)['确认兑换']
        self.select_second()
        self.earn_sand()

        async def lost(reply, verify):
            verify()
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            self.ask('makina 商品 2', receive=lost)
        before = self.balance()
        self.assert_expired(self.ask(button))
        self.assertFalse(self.rows('SELECT player,item_id,price FROM purchase'))
        self.assertEqual(self.balance(), before)
        fresh = self.ask('makina 商品 2')
        self.ask(dict(actions(fresh))['确认兑换'])
        self.assertEqual(self.rows('SELECT player,item_id,price FROM purchase'), [('20002', 'rhythm_roamer', 80)])
        self.assertEqual(self.balance(), before - 80)

    def shared(self, subject):
        preview = self.ask('makina 分享 ' + subject)
        sent = self.ask(dict(actions(preview))['确认分享'])
        self.assertIsNotNone(sent.card)
        self.assertEqual(preview.screen.feature.card, sent.screen.feature.card)
        self.assertEqual(actions(sent), [('打开真希奈', 'makina')])
        visible = []
        for reply in (preview, sent):
            self.assertEqual(reply.player, '')
            for private in (self.w.alias, self.w.fx.actor, self.w.fx.player, '私下称呼'):
                self.assertNotIn(private, repr((reply.text, reply.caption, reply.screen.feature.card)))
            image = render_text_image(reply, available_font('/unused'))
            visible.append((reply.text, reply.caption, sha256(image.getbuffer()).hexdigest()))
        return visible

    def test_all_shared_images_are_identical_after_a_name_change(self):
        self.ready()
        for week in range(3):
            if week:
                self.w.day(week * 7)
            self.w.play(range(1, 7))
            self.ask('makina 结算')
        self.w.day(366)
        for page in ('回信 1', '季度 1', '周年'):
            self.ask('makina ' + page)
        subjects = ('回忆 1', '回信 1', '季度 1', '周年')
        before = {subject: self.shared(subject) for subject in subjects}
        self.w.alias = '换过的游戏名'
        self.w.now += 240
        self.w.publish(self.w.now - 5)
        changed = self.ask('makina 称呼 私下称呼')
        self.assertEqual(changed.player, self.w.alias)
        self.assertIn('私下称呼', self.ask('makina 称呼').text)
        for subject in subjects:
            with self.subTest(subject=subject):
                self.assertEqual(self.shared(subject), before[subject])
