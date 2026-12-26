"""Public commands, board labels and a real OneBot message with no QQ keyboard."""
import os
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nonebot.adapters.onebot.v11 import Message, PrivateMessageEvent
from nonebot.exception import FinishedException
from experience_r2 import Room
from experience_wardrobe import savings
from test_r2b_bond import Case as BondCase
from taiko_bot.makina import service, visits
from taiko_bot.makina.presentation import copy, menu
from taiko_bot.makina.presentation.render import help_reply
from taiko_bot.makina.presentation.safety import UnsafeCopy
from taiko_bot.makina.qq import Command, ROUTE, parse
from taiko_bot.makina.release_calendar import ANCHOR, STARTS, WEEK
from taiko_bot.runtime.player import makina
from taiko_bot.runtime.player.center import helpers
from taiko_bot.runtime.player.makina_keyboard import EXTERNAL, build_keyboard


def actions(reply):
    board = build_keyboard(reply.controls)
    return [(button.render_data.label, button.action.data) for row in board.content.rows for button in row.buttons]


class EntryPoints(unittest.TestCase):
    def test_help_is_actionable_even_before_binding(self):
        reply = help_reply()
        self.assertEqual(actions(reply), list(reply.controls))
        for text in (STARTS, '12 张', '起点', '无法确认', '原推荐目标', '清单只记选曲', '预览', '群友', '10 分钟'):
            self.assertIn(text, reply.text)
        for text in re.findall('「([^」]+)」', reply.text):
            if text.startswith('makina') or text in EXTERNAL:
                self.assertTrue(text in EXTERNAL or parse(text).page_name != '用法', text)
        for label in ('自主练习', '当前推荐', '适用目标', '下次清单', '更多'):
            self.assertIn(label, dict(reply.controls))
        for _, rows in menu.GROUPS:
            for name, _ in rows:
                self.assertNotEqual(parse('makina ' + name).page_name, '用法')

    def test_aliases_and_old_buttons_are_unambiguous(self):
        for prefix in ('makina', 'MAKINA', '真希奈', '我的Makina', '我的 真希奈', '/makina', '/我的真希奈'):
            self.assertTrue(ROUTE.fullmatch(prefix))
            self.assertEqual(parse(prefix), Command('主页'))
            self.assertEqual(parse(prefix + ' 自主练习 第2页'), Command('自主练习', page=2))
            for old in ('详情', '接受', '放弃', '替换', '同谱目标', '选择练习', '长期关注'):
                self.assertEqual(parse(prefix + ' ' + old + ' 1'), Command('任务'))
        for left, right in (('菜单', '更多'), ('全部功能', '更多'), ('加入清单', '清单'),
                            ('商店 称号 2', '商店 第2页'), ('装扮', '商店 装扮'), ('装扮商店', '装扮'),
                            ('商店 主题', '主题'), ('卸下 称号', '卸下称号'), ('强度 均衡', '强度 适当'),
                            ('季度 0', '季度 序章'), ('季度 第2章 随笔', '季度 2 随笔'),
                            ('回信 第2封', '回信 2'), ('故事 第2篇', '故事 2')):
            self.assertEqual(parse('makina ' + left), parse('makina ' + right))
        self.assertIsNone(parse('makina清单'))
        self.assertEqual(parse('makina 成就').page_name, '成就')
        self.assertEqual(parse('makina 成就 1').page_name, '成就主题')


class Nickname(BondCase):
    def test_game_name_is_never_embedded_in_an_executable_button(self):
        w = self.world()
        self.start(self.week)
        self.give(bond=8)
        publish = w.fx.publish
        w.fx.publish = lambda current: publish(dict(current, profile={'mydon_name': '白鼓小夏'}))
        w.now += 80
        w.publish(w.now - 5)
        for command in ('称呼', '称呼 小雪', '称呼 默认'):
            reply = self.send('makina ' + command)
            self.assertEqual(reply.player, '白鼓小夏')
            self.assertTrue(reply.screen.feature.unlocked)
            self.assertNotIn('白鼓小夏', str(actions(reply)))
            self.assertNotIn('小雪', str(actions(reply)))
            self.assertEqual('恢复默认' in dict(actions(reply)), command == '称呼 小雪')
        with self.assertRaises(UnsafeCopy):
            build_keyboard((('使用游戏名', 'makina 称呼 白鼓小夏'),))


class Conversation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.w = w = Room(folder.name, delivered=False)
        w.now = ANCHOR + 3600
        publish = w.fx.publish
        w.fx.publish = lambda current: publish(dict(current, profile={'mydon_name': '蓝小鼓'}))
        w.publish(w.now - 5)
        self.event = PrivateMessageEvent(time=w.now, self_id=1, post_type='message', user_id=100000,
            message_type='private', sub_type='friend', message=Message('makina'), message_id=1,
            raw_message='makina', font=0, sender={'user_id': 100000})
        self.assertEqual((await w.reply('makina')).player, '蓝小鼓')

    async def onebot(self, command, *, fallback=False):
        """One message from the authorized service via the genuine adapter, with no live Bot."""
        w, replies, messages = self.w, [], []

        async def finish(message, **options):
            messages.append(message)
            raise FinishedException

        async def deliver(reply, verify):
            replies.append(reply)
            await makina.send_verified(helpers, SimpleNamespace(finish=finish), self.event, reply.text, verify,
                                       controls=reply.controls, image=reply.card is not None, reply=reply)

        with patch.dict(os.environ, TAIKO_CENTER_ROOT=str(w.path.parent)), patch.object(
                makina, 'render_text_image', wraps=makina.render_text_image,
                side_effect=OSError('no font') if fallback else None):
            await service.handle_text(w.fx.actor, command, w.fx.reader, w.engine, None, send_rendered=deliver,
                clock=lambda: w.now, conversation=visits.conversation_key(self.event, w.fx.actor))
        self.assertEqual((len(replies), len(messages)), (1, 1))
        if fallback:
            self.assertIsInstance(messages[0], str)
            self.assertIn(replies[0].text, messages[0])
            return replies[0], messages[0]
        message = Message(messages[0])
        self.assertEqual(len(message['image']), 1)
        return replies[0], message.extract_plain_text()

    async def test_unrecognized_suffix_only_returns_help(self):
        async def send(text, verify, *, controls):
            self.assertIsNone(verify)
            self.assertEqual(text, copy.HELP)
            self.assertTrue(build_keyboard(controls))
            sent.append(text)

        sent = []
        wrong = ('帮助', '用法', '练习', '推荐歌曲', '周信', '加入清单 1', '加入清单 自主 0', '方向 适当',
                 '确认兑换', '确认分享 1', '收藏 1', '分享 回信', '分享 周年 1', '回忆卡 -1', '故事 01')
        for text in wrong:
            self.assertTrue(await service.handle_text('none', 'makina ' + text, None, None, send))
        self.assertEqual(len(sent), len(wrong))

    async def test_positions_in_a_letter_and_a_self_page_are_not_action_numbers(self):
        w = self.w
        w.practice(1, 2, 3, high_score=950000)
        await w.reply('makina 结算')
        for fallback in (False, True):
            reply, text = await self.onebot('makina 自主练习', fallback=fallback)
            commands = [(label, command) for label, command in actions(reply) if '加入清单 自主' in command]
            self.assertEqual(len(commands), 3)
            self.assertTrue(any(parse(command).number != i for i, (_, command) in enumerate(commands, 1)))
            for label, command in commands:
                self.assertIn(f'{label}「{command}」', text)
        w.now += WEEK
        letter, text = await self.onebot('makina 回信')
        label, command = next(row for row in actions(letter) if '加入清单 自主' in row[1])
        self.assertIn(f'{label}「{command}」', text)
        self.assertIn('加好了', (await w.reply(command)).text)
        self.assertIn('已经在清单里', (await w.reply(command)).text)
        with w.engine.ledger.snapshot() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM practice_target').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM practice_checklist').fetchone()[0], 1)

    async def test_old_practice_commands_and_current_goals_use_only_verified_ids(self):
        w = self.w
        w.fx.offer(w.cards)
        w.deliver()
        for text in ('makina 接受 1', '真希奈 放弃 2'):
            reply, _ = await self.onebot(text)
            self.assertIn('当前推荐', reply.text)
        for fallback in (False, True):
            reply, text = await self.onebot('makina 适用目标', fallback=fallback)
            commands = [(name, cmd) for name, cmd in actions(reply) if '加入清单 目标' in cmd]
            self.assertTrue(commands)
            for label, cmd in commands:
                self.assertIn(f'{label}「{cmd}」', text)
        self.assertIn('加好了', (await w.reply(commands[0][1])).text)

    async def test_preview_and_anonymous_card_never_include_opaque_button_data_or_name(self):
        w = self.w
        w.practice(2, high_score=950000)
        await w.reply('makina 结算')
        for fallback in (False, True):
            preview, pending = await self.onebot('makina 分享 回忆 1', fallback=fallback)
            self.assertIn('当前聊天', pending)
            self.assertIn('makina 确认分享', pending)
            self.assertIn('makina 取消分享', pending)
            ref = parse(dict(actions(preview))['确认分享']).share_ref
            self.assertTrue(ref)
            sent, confirmed = await self.onebot('makina 确认分享', fallback=fallback)
            self.assertEqual(preview.screen.feature.card, sent.screen.feature.card)
            for private in ('蓝小鼓', w.fx.player, w.fx.actor, ref):
                self.assertNotIn(private, pending + confirmed)
            self.assertNotIn('makina', confirmed)
            _, cancelled = await self.onebot('makina 取消分享', fallback=True)
            self.assertIn('这次不分享', cancelled)

    async def test_product_quotes_and_the_two_purchase_spellings(self):
        w = self.w
        savings(w, 2400)
        for number, buy in ((301, '兑换'), (302, '确认兑换')):
            before = await w.reply(f'makina {buy} {number}')
            self.assertNotIn('兑换成功', before.text)
            quote = await w.reply(f'makina 商品 {number}')
            command = dict(actions(quote))['确认兑换']
            self.assertEqual(parse(command).verb, parse(f'makina {buy} {number}').verb)
            self.assertIn('兑换成功', (await w.reply(f'makina {buy} {number}')).text)
            self.assertNotIn('兑换成功', (await w.reply(command)).text)
        with w.engine.ledger.snapshot() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM purchase').fetchone()[0], 2)
