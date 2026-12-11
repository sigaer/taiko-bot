"""Continuous state retains the existing UI 2.0 scene instead of a text-card fallback."""
from dataclasses import replace
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from experience import World
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import _prepare
from taiko_bot.makina.presentation.canvas import Canvas, Fonts, TEAL
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.layouts import generic, home
from taiko_bot.makina.presentation.models import Card, Panel


class ContinuousImageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.world = World(scratch.name)
        self.font = available_font('/unused')

    def reply(self, text):
        w = self.world
        with w.fx.reader.grant(w.fx.actor) as grant:
            return _prepare(w.engine, grant, parse(text), w.now).reply

    def test_home_preserves_the_colored_hero_and_existing_scene(self):
        reply = self.reply('我的Makina')
        self.assertIsNotNone(reply.screen)
        self.assertTrue(reply.screen.continuous)
        data = render_text_image(reply, self.font).getvalue()
        self.assertNotEqual(data, render_text_image(replace(reply, screen=None), self.font).getvalue())
        with Image.open(BytesIO(data)) as picture:
            self.assertEqual(picture.getpixel((0, 0)), tuple(bytes.fromhex(TEAL[1:])))
            self.assertEqual(picture.width, 1040)
        (Path(os.environ['QA_EVIDENCE_DIR'])/'continuous-home-restored.png').write_bytes(data)

    def test_home_draws_the_actual_budget_without_weekly_task_or_exchange_copy(self):
        screen = replace(self.reply('我的Makina').screen, opportunities_used=9)
        canvas = Canvas(Fonts(self.font))
        home(canvas, screen)
        text = '\n'.join(canvas.strings)
        self.assertIn('本周奖励机会 9/12', text)
        self.assertIn('剩余 3 次', text)
        self.assertNotIn('本周练习', text)
        self.assertNotIn('任务强度', text)
        self.assertNotIn('替换机会', text)
        # The home shows saved preferences and their effective time beside the allowance.
        self.assertNotIn('次数用完后', text)
        self.assertIn('练习方向 · 均衡', text)
        self.assertIn('练习强度 · 均衡', text)
        self.assertIn('下次', text)
        self.assertIn('当前目标和进度保留', text)

    def test_settlement_picture_only_draws_practice_progress(self):
        reply = self.reply('makina 结算')
        drawn, original = [], Canvas.render
        def capture(canvas, *args, **kwargs):
            drawn.extend(canvas.strings)
            return original(canvas, *args, **kwargs)
        with patch.object(Canvas, 'render', capture):
            self.assertTrue(render_text_image(reply, self.font).getvalue())
        self.assertNotIn('本周奖励机会', ''.join(drawn))
        self.assertNotIn('额度', ''.join(drawn))
        self.assertIn('练习进度', ''.join(drawn))

    def test_unchanged_growth_and_shop_pages_keep_their_own_layouts(self):
        for command, page in (('makina 成长', 'growth'), ('makina 商店', 'shop')):
            reply = self.reply(command)
            self.assertIsNotNone(reply.screen)
            self.assertEqual(reply.screen.page, page)
            self.assertTrue(render_text_image(reply, self.font).getvalue())

    def test_week_records_draw_a_picture_with_no_or_one_entry(self):
        # A lone timeline entry once drew a zero-height rail, which PIL refuses, so the page fell back to text.
        reply = self.reply('makina 本周练习记录')
        self.assertFalse(reply.card.timeline)  # the empty note is a plain card
        self.assertTrue(render_text_image(reply, self.font).getvalue())
        for count in (1, 3):
            canvas = Canvas(Fonts(self.font))
            panels = tuple(Panel(f'12-0{i + 1}', '练习记录', '游玩记录') for i in range(count))
            height = generic(canvas, Card('本周练习记录', '', panels, timeline=True))
            rails = [op for op in canvas.ops if op[0] == 'rect' and op[3] - op[1] == 4]
            self.assertEqual(len(rails), int(count > 1))
            self.assertEqual(sum(op[0] == 'ellipse' for op in canvas.ops), count)
            self.assertTrue(canvas.render(height).getvalue())
