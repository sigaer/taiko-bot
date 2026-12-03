"""Text-card and transport unit checks; no Bot instance or QQ conversation."""
import asyncio
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
from nonebot.exception import FinishedException

from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.models import RenderedReply
from taiko_bot.makina.presentation.safety import UnsafeCopy
from taiko_bot.runtime.player.center import helpers
from taiko_bot.runtime.player.makina import DeliveryFailed, send_verified


class TextImageTests(unittest.TestCase):
    def test_chinese_japanese_and_wrapped_text_render_without_clipping(self):
        font = available_font('/home/sigaer/taiko')
        from fontTools.ttLib import TTFont
        with TTFont(font) as loaded:
            charset = loaded.getBestCmap()
            self.assertTrue(all(ord(c) in charset for c in '中文の歌難易度鬼譜★'))
        reply = RenderedReply('真希奈 · 本周练习\n\n' + '中文の歌 · 鬼谱 · 9★' * 20)
        first = render_text_image(reply, font).getvalue()
        self.assertEqual(first, render_text_image(reply, font).getvalue())
        with Image.open(BytesIO(first)) as image:
            self.assertEqual(image.width, 1040)
            self.assertGreater(image.height, 300)
            self.assertLess(image.height, 6000)

    def test_raw_objects_and_forbidden_copy_cannot_be_hidden_in_an_image(self):
        font = available_font('/home/sigaer/taiko')
        with self.assertRaises(TypeError):
            render_text_image({'text': '歌曲'}, font)
        with self.assertRaises(UnsafeCopy):
            render_text_image(RenderedReply('song:1:course:4'), font)

    def test_image_and_buttons_share_one_authorized_send_and_timeout_is_not_retried(self):
        from taiko_bot.runtime.player.center import messages
        order, sent = [], []
        def verify():
            order.append('verify')
        def cache(image, **kwargs):
            self.assertEqual(order[-1], 'verify')
            order.append('cache')
            return 'https://example.invalid/makina-unit.png'
        class Transport:
            fail = False
            async def send(self, message):
                order.append('send')
                sent.append(message)
                if self.fail:
                    raise TimeoutError('unit transport timeout')
            async def finish(self):
                raise FinishedException()
        transport = Transport()
        event = SimpleNamespace(group_openid='unit-group', id='unit-message')
        with patch.object(messages, 'cache_markdown_image_url', cache):
            asyncio.run(send_verified(helpers, transport, event, '中文の歌 · 鬼谱 · 9★', verify,
                controls=(('查看练习详情 16', 'makina 详情 16'),), image=True))
            self.assertEqual(len(sent), 1)
            self.assertTrue(sent[0]['markdown'])
            self.assertTrue(sent[0]['keyboard'])
            self.assertNotIn('中文の歌', sent[0]['markdown'][0].data['markdown'].content)
            transport.fail = True
            with self.assertRaises(DeliveryFailed):
                asyncio.run(send_verified(helpers, transport, event, '本周练习', verify, image=True))
            self.assertEqual(len(sent), 2)



class PictureLayoutTests(unittest.TestCase):
    """UI 2.0 page layouts over synthetic display DTOs only."""

    def setUp(self):
        from scripts.makina.render_ui2_examples import example
        self.base = example()
        self.font = available_font('/home/sigaer/taiko')

    def picture(self, screen):
        from taiko_bot.makina.presentation import render
        reply = render(screen)
        data = render_text_image(reply, self.font).getvalue()
        with Image.open(BytesIO(data)) as image:
            self.assertEqual(image.width, 1040)
            self.assertGreater(image.height, 300)
        return reply, data

    def test_home_practices_and_detail_have_their_own_deterministic_layout(self):
        from dataclasses import replace
        from taiko_bot.makina.presentation import layouts
        from taiko_bot.makina.presentation.render import PICTURES
        self.assertEqual(PICTURES, set(layouts.PAGES))
        for page in sorted(PICTURES):
            reply, first = self.picture(replace(self.base, page=page))
            self.assertIsNotNone(reply.screen)
            self.assertEqual(first, render_text_image(reply, self.font).getvalue())
        for page in ('achievements', 'shop', 'inventory', 'memories', 'history'):
            self.assertIsNone(self.picture(replace(self.base, page=page))[0].screen)

    def test_every_status_level_and_empty_state_still_renders(self):
        from dataclasses import replace
        from taiko_bot.makina.presentation import copy
        from taiko_bot.makina.presentation.models import ChartDisplay, CollectionDisplay
        row = self.base.practices[3]
        for status in copy.STATUS.values():
            for level in copy.LEVELS.values():
                rows = (replace(row, status=status, level=level, chart=ChartDisplay()),)
                for page in ('practices', 'detail'):
                    self.picture(replace(self.base, page=page, practices=rows))
        many = tuple(replace(row, number=number, goal='将个人最佳成绩提升到 1,000,000 分 ' * 3) for number in range(100, 117))
        self.picture(replace(self.base, page='practices', practices=many))
        self.picture(replace(self.base, page='practices', practices=()))
        missing = replace(self.base, page='detail', selected_practice=999)
        from taiko_bot.makina.presentation import render
        self.assertIsNone(render(missing).card)
        quiet = replace(self.base, page='home', collection=CollectionDisplay(),
                        profile=replace(self.base.profile, needed=None, bond_needed=None),
                        week=replace(self.base.week, growth=0, stage=0, available_stages=0,
                                     phase='本周已结束，仍可补记完成的练习'))
        self.picture(quiet)

    def test_copy_drawn_only_in_the_picture_is_still_guarded(self):
        from dataclasses import replace
        from taiko_bot.makina.presentation import render
        for page in ('home', 'practices', 'detail'):
            reply = render(replace(self.base, page=page))
            unsafe = replace(reply.screen, week=replace(reply.screen.week, start='chartId', phase='actionId'),
                             exchanges_left='publicationId')
            with self.assertRaises(UnsafeCopy):
                render_text_image(replace(reply, screen=unsafe), self.font)

    def test_a_failed_picture_becomes_one_text_reply_and_unsafe_copy_is_never_sent(self):
        from taiko_bot.makina.presentation import render
        from taiko_bot.runtime.player import makina
        from taiko_bot.runtime.player.center import messages
        reply = render(self.base)
        sent = []

        class Transport:
            async def send(self, *args):
                sent.append(args[-1])

            async def finish(self):
                raise FinishedException()

        event = SimpleNamespace(group_openid='unit-group', id='unit-message')

        def broken(*args):
            raise OSError('unit font failure')

        def unsafe(*args):
            raise UnsafeCopy('unit unsafe copy')

        with patch.object(messages, 'cache_markdown_image_url', lambda image, **kwargs: self.fail('no picture expected')):
            with patch.object(makina, 'render_text_image', broken):
                asyncio.run(send_verified(helpers, Transport(), event, reply.text, lambda: None,
                                          controls=reply.controls, image=True, reply=reply))
            self.assertEqual(len(sent), 1)
            self.assertIn('成长档案', sent[0]['markdown'][0].data['markdown'].content)
            self.assertTrue(sent[0]['keyboard'])
            with patch.object(makina, 'render_text_image', unsafe):
                with self.assertRaises(UnsafeCopy):
                    asyncio.run(send_verified(helpers, Transport(), event, reply.text, lambda: None,
                                              controls=reply.controls, image=True, reply=reply))
            self.assertEqual(len(sent), 1)
