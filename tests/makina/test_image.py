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
            self.assertGreater(image.height, 200)
        return reply, data

    # The number each page selects in the synthetic example.
    SELECTED = {'memory_detail': 1, 'product': 2, 'achievement_detail': 2}

    def page(self, name, **changes):
        from dataclasses import replace
        return replace(self.base, page=name, selected_practice=self.SELECTED.get(name, 4), **changes)

    def test_every_picture_page_has_its_own_deterministic_layout(self):
        from taiko_bot.makina.presentation import image
        from taiko_bot.makina.presentation.render import PICTURES
        self.assertEqual(PICTURES, set(image.PAGES))
        for page in sorted(PICTURES):
            with self.subTest(page=page):
                reply, first = self.picture(self.page(page))
                self.assertIsNotNone(reply.screen)
                self.assertEqual(first, render_text_image(reply, self.font).getvalue())
        # A reply without a display DTO still falls back to the shared card column.
        from dataclasses import replace
        reply, own = self.picture(self.page('legacy'))
        shared = render_text_image(replace(reply, screen=None), self.font).getvalue()
        self.assertNotEqual(own, shared)
        with Image.open(BytesIO(shared)) as image:
            self.assertEqual(image.width, 1040)

    def test_short_results_stay_text_and_embedded_notices_are_not_repeated(self):
        from taiko_bot.makina.presentation import copy, render
        from taiko_bot.makina.presentation.models import NoticeDisplay
        from taiko_bot.makina.reason_codes import NoticeCode
        for page in ('accept', 'abandon', 'replace', 'practice_buttons', 'purchase_result', 'wear_result',
                     'equip_prompt', 'unequip_prompt'):
            reply = render(self.page(page))
            self.assertIsNone(reply.card, page)
            self.assertIsNone(reply.screen, page)
        settled = render(self.page('settle', notice=NoticeDisplay(NoticeCode.SETTLED, completed=1)))
        self.assertEqual(settled.caption, '这次新记下了 1 次游玩，成长已经更新。')
        self.assertEqual(settled.text.count(settled.caption), 1)
        self.assertIn(copy.settle_cheer(settled.screen), settled.text)
        saved = render(self.page('focus', preference_saved=True))
        self.assertEqual(saved.caption, copy.PREFERENCE_SAVED)
        self.assertEqual(saved.text.count(copy.PREFERENCE_SAVED), 1)
        self.assertEqual(render(self.page('preferences')).caption, '')

    def test_every_status_level_and_empty_state_still_renders(self):
        from dataclasses import replace
        from taiko_bot.makina.presentation import copy, render
        from taiko_bot.makina.presentation.models import ChartDisplay, CollectionDisplay, LegacyDisplay
        from taiko_bot.makina.presentation.render import PICTURES
        row = self.base.practices[3]
        for status in copy.STATUS.values():
            for level in copy.LEVELS.values():
                rows = (replace(row, status=status, level=level, chart=ChartDisplay()),)
                for page in ('practices', 'week', 'settle'):
                    self.picture(replace(self.base, page=page, practices=rows))
        many = tuple(replace(row, number=number, goal='将个人最佳成绩提升到 1,000,000 分 ' * 3) for number in range(100, 117))
        self.picture(replace(self.base, page='practices', practices=many))
        self.picture(replace(self.base, page='practices', practices=()))
        for page in ('product', 'achievement_detail', 'memory_detail'):
            self.assertIsNone(render(replace(self.base, page=page, selected_practice=999)).screen, page)

        quiet = dict(collection=CollectionDisplay(), legacy=LegacyDisplay(), practices=(), rewards=(), history=(),
                     rewards_total=0,
                     history_total=0, profile=replace(self.base.profile, needed=None, bond_needed=None, sand=0),
                     week=replace(self.base.week, growth=0, stage=0, available_stages=0,
                                  phase='本周已结束，仍可补记完成的练习'))
        long = '很长很长的名字和说明文字' * 6
        titles = tuple(replace(t, name=long, description=long, equipped=False, price=t.price and 123456)
                       for t in self.base.collection.titles)
        families = tuple(replace(f, name=long, rule=long, stages=tuple(
            replace(s, name=long, title=long, inherited=True) for s in f.stages)) for f in self.base.collection.families)
        memories = tuple(replace(m, name=long, description=long, context=long, companion=long)
                         for m in self.base.collection.memories)
        told = self.base.legacy
        legacy = replace(told, origin=long, source=long, comparison=long,
                         metrics=tuple(replace(m, name=long, value=long, note=long) for m in told.metrics),
                         baseline_metrics=tuple(replace(m, value=long) for m in told.baseline_metrics),
                         milestones=tuple(replace(m, family=long, name=long, goal=long, status=long, title=long)
                                          for m in told.milestones))
        crowded = dict(collection=CollectionDisplay(families, titles, memories=memories), legacy=legacy,
                       rewards=tuple(replace(r, label=long, growth=12345, experience=12345, sand=12345, bond=12345,
                                             chart=ChartDisplay(long, '鬼谱', 10)) for r in self.base.rewards),
                       history=tuple(replace(h, description=long) for h in self.base.history))
        done = dict(collection=replace(self.base.collection, families=tuple(
            replace(f, stages=tuple(replace(s, unlocked=True) for s in f.stages))
            for f in self.base.collection.families)))
        for page in sorted(PICTURES):
            for name, changes in (('quiet', quiet), ('crowded', crowded), ('done', done), ('past the last page',
                                                                                           dict(page_index=999))):
                with self.subTest(page=page, state=name):
                    screen = self.page(page, **changes)
                    if render(screen).card is None:
                        continue  # nothing is selected in this state, so the reply is a short text
                    self.picture(screen)

    def test_copy_drawn_only_in_the_picture_is_still_guarded(self):
        from dataclasses import replace
        from taiko_bot.makina.presentation import render
        from taiko_bot.makina.presentation.render import PICTURES
        # The preference pictures draw configured option names only: no field of the screen reaches them as text.
        for page in sorted(PICTURES - {'preferences', 'focus', 'intensity'}):
            reply = render(self.page(page))
            screen, kit = reply.screen, reply.screen.collection
            unsafe = replace(
                screen,
                week=replace(screen.week, start='chartId', phase='actionId'),
                profile=replace(screen.profile, level='chartId', bond_level='actionId'),
                practices=tuple(replace(row, goal='raw reason') for row in screen.practices),
                rewards=tuple(replace(row, label='Traceback') for row in screen.rewards),
                history=tuple(replace(row, description='sqlite3') for row in screen.history),
                legacy=replace(screen.legacy, source='source_account', milestones=tuple(
                    replace(row, status='lower_bound') for row in screen.legacy.milestones)),
                collection=replace(
                    kit, titles=tuple(replace(t, description='item_id') for t in kit.titles),
                    families=tuple(replace(f, rule='fingerprint', unit='lifecycle') for f in kit.families),
                    memories=tuple(replace(m, description='growth_memory', companion='occurred_at')
                                   for m in kit.memories)))
            with self.subTest(page=page), self.assertRaises(UnsafeCopy):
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
