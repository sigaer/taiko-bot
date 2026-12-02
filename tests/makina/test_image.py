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

