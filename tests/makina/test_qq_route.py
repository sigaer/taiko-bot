"""In-process NoneBot matcher, OneBot event and transport, synthetic SQL/score owners."""
import asyncio
from functools import partial
import os
import re
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nonebot.adapters.onebot.v11 import Bot, Message, PrivateMessageEvent
from nonebot.rule import Rule
from experience import World
from taiko_bot.makina.service import handle_text
from taiko_bot.runtime.player import makina
from taiko_bot.runtime.player.center import helpers


class InProcessBot(Bot):
    def __init__(self):
        super().__init__(adapter=SimpleNamespace(get_name=lambda: "OneBot V11"), self_id="1")
        self.sent = []
        self.fail = False

    async def send(self, event, message, **kwargs):
        if self.fail:
            raise TimeoutError('no adapter acknowledgement')
        self.sent.append(str(message))


class RegisteredRoute(unittest.TestCase):
    def test_registered_matcher_with_onebot_qq_messages(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as root:
            world = World(root)
            host = SimpleNamespace(helpers=helpers, create_provider=lambda: world.fx.provider,
                                   feature_on=lambda _: Rule())
            cls = makina.install(host)
            self.addCleanup(cls.destroy)
            bot = InProcessBot()
            replies = []
            deliver = makina.send_verified

            async def acknowledged(*args, **kwargs):
                # Pages with a card reach QQ as an image. Keep the words each
                # acknowledged reply was rendered from.
                await deliver(*args, **kwargs)
                replies.append(args[3])

            async def message(text):
                evt = PrivateMessageEvent(time=world.now, self_id=1, post_type='message', user_id=100000,
                    message_type='private', sub_type='friend', message=Message(text), message_id=1,
                    raw_message=text, font=0, sender={'user_id':100000})
                state = {}
                self.assertTrue(await cls.rule(bot, evt, state))
                await cls().run(bot, evt, state)

            async def scenario():
                await message('我的真希奈')
                self.assertIn('[CQ:image', bot.sent[-1])
                self.assertIn('累计经验 0', replies[-1])
                bot.fail = True
                before = world.fx.store.events()
                await message('真希奈 委托')
                self.assertEqual(world.fx.store.events(), before)
                bot.fail = False
                await message('真希奈 委托')
                self.assertTrue(any(e['eventType'] == 'RecommendationDelivered' for e in world.fx.store.events()))
                await message('真希奈 任务')
                mid = re.search(r'^练习 (\d+) ', replies[-1], re.M)[1]
                await message(f'真希奈 接受 {mid}')
                self.assertIn('约好了', replies[-1])
                world.play()
                await message('真希奈 结算')
                self.assertRegex(replies[-1], r'完成 [1-9]\d* 项')
                await message(f'真希奈 详情 {mid}')
                self.assertIn('已完成', replies[-1])
                self.assertNotIn('证据 A', replies[-1])
                self.assertNotIn('证据 A', ''.join(bot.sent))

            env = dict(TAIKO_CENTER_ROOT=root, TAIKO_USERDATA_DIR=str(world.fx.userdata),
                       TAIKO_R21_STATE=str(world.fx.batches), TAIKO_MAKINA_STATE=str(world.path.parent))
            with patch.dict(os.environ, env), patch.object(makina, 'send_verified', acknowledged), \
                    patch.object(makina, 'handle_text', partial(handle_text, clock=lambda: world.now)):
                asyncio.run(scenario())

    def test_official_qq_proactive_ack_and_revocation_before_fallback(self):
        from nonebot.exception import FinishedException
        from taiko_bot.makina.native import NativeReadError

        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as root:
            world = World(root)
            event = SimpleNamespace(group_openid='synthetic_group', id='qa-message')
            proactive = []

            class OfficialTransport:
                change_binding = True

                async def send(self, message):
                    if self.change_binding:
                        world.fx.state.virtual = True
                    raise RuntimeError('40034128')

                async def send_to_group(self, **kwargs):
                    # A reply that carries buttons travels as markdown.
                    proactive.append(''.join(part.data['markdown'].content for part in kwargs['message']['markdown']))

                async def finish(self):
                    raise FinishedException()

            transport = OfficialTransport()
            before = world.fx.store.events()
            async def send(text, verify, *, controls=()):
                await makina.send_verified(helpers, transport, event, text, verify, controls=controls)
            with self.assertRaises(NativeReadError):
                asyncio.run(world.command('真希奈 委托', send))
            self.assertEqual(proactive, [])
            self.assertEqual(world.fx.store.events(), before)
            world.fx.state.virtual = False
            transport.change_binding = False
            asyncio.run(world.command('真希奈 委托', send))
            self.assertEqual(len(proactive), 1)
            self.assertIn('合成曲', proactive[0])
            from taiko_bot.makina.service import _prepare
            from taiko_bot.makina.qq import parse
            with world.fx.reader.grant(world.fx.actor) as grant:
                expected = {action for _, action in _prepare(world.engine, grant, parse('makina 委托'), world.now).shown}
            self.assertTrue(expected)
            self.assertTrue(expected <= {e['actionId'] for e in world.fx.store.events() if e['eventType']=='RecommendationDelivered'})
