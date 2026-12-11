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
        self.assertIsNotNone(reply.screen)
        drawn, original = [], Canvas.render
        def capture(canvas, *args, **kwargs):
            drawn.extend(canvas.strings)
            return original(canvas, *args, **kwargs)
        with patch.object(Canvas, 'render', capture):
            self.assertTrue(render_text_image(reply, self.font).getvalue())
        self.assertNotIn('本周奖励机会', ''.join(drawn))
        self.assertNotIn('额度', ''.join(drawn))
        self.assertIn('练习进度', ''.join(drawn))

    def test_week_keeps_growth_stages_and_draws_the_actual_independent_allowance(self):
        from taiko_bot.makina.presentation.continuous_journal import week
        reply = self.reply('makina 周计划')
        self.assertIsNotNone(reply.screen)
        for used in (0, 9, 12):
            screen = replace(reply.screen, opportunities_used=used)
            canvas = Canvas(Fonts(self.font))
            height = week(canvas, screen)
            text = ''.join(canvas.strings)
            for label in ('本周成长', '成长阶段', '本周奖励机会', '已使用', '剩余', '每周 12 次',
                          '每周一', '当前目标和进度保留'):
                self.assertIn(label, text)
            self.assertIn(str(used), canvas.strings)
            self.assertIn(str(12-used), canvas.strings)
            for retired in ('本周计划', '本周练习', '任务强度', '已固定', '暂无适合的练习'):
                self.assertNotIn(retired, text)
            self.assertTrue(canvas.render(height).getvalue())

    def test_progress_picture_keeps_zero_and_new_play_feedback_without_old_mission_counts(self):
        from taiko_bot.makina.presentation import copy
        from taiko_bot.makina.presentation.continuous_journal import settle
        reply = self.reply('makina 结算')
        for completed in (0, 2):
            screen = replace(reply.screen, notice=replace(reply.screen.notice, completed=completed))
            canvas = Canvas(Fonts(self.font))
            height = settle(canvas, screen)
            self.assertIn(copy.notice_text(screen.notice), ''.join(canvas.strings))
            self.assertIn(str(completed), canvas.strings)
            for retired in ('已固定', '待游玩', '已完成', '本周奖励机会'):
                self.assertNotIn(retired, ''.join(canvas.strings))
            data = canvas.render(height).getvalue()
            (Path(os.environ['QA_EVIDENCE_DIR'])/f'continuous-settle-{completed}.png').write_bytes(data)

    def test_unchanged_growth_and_shop_pages_keep_their_own_layouts(self):
        for command, page in (('makina 成长', 'growth'), ('makina 商店', 'shop')):
            reply = self.reply(command)
            self.assertIsNotNone(reply.screen)
            self.assertEqual(reply.screen.page, page)
            self.assertTrue(render_text_image(reply, self.font).getvalue())

    def test_preferences_direction_and_intensity_keep_their_option_card_layout(self):
        from taiko_bot.makina.presentation.journal import preferences
        for command, page in (('makina 偏好', 'preferences'), ('makina 方向', 'focus'),
                              ('makina 强度', 'intensity')):
            reply = self.reply(command)
            self.assertIsNotNone(reply.screen)
            self.assertEqual(reply.screen.page, page)
            self.assertTrue(reply.screen.continuous)
            data = render_text_image(reply, self.font).getvalue()
            self.assertNotEqual(data, render_text_image(replace(reply, screen=None), self.font).getvalue())
            canvas = Canvas(Fonts(self.font))
            preferences(canvas, reply.screen)
            text = ''.join(canvas.strings)
            for option in ('均衡', '探索', '成绩', '专项', '皇冠', '轻松', '挑战'):
                self.assertIn(option, text)
            self.assertIn('练习强度', text)
            self.assertIn('下次换一批生效', text)
            self.assertIn('当前目标和进度保留', text)
            self.assertIn('当前', text)
            (Path(os.environ['QA_EVIDENCE_DIR'])/f'continuous-{page}-restored.png').write_bytes(data)

    def test_saved_preferences_show_the_selected_value_and_acknowledgement_in_the_picture(self):
        from taiko_bot.makina.presentation import copy
        from taiko_bot.makina.presentation.journal import preferences
        for command, value in (('makina 方向 专项', '专项'), ('makina 强度 挑战', '挑战')):
            reply = self.reply(command)
            self.assertTrue(reply.screen.preference_saved)
            self.assertIn((value+'（已选）', command), reply.controls)
            canvas = Canvas(Fonts(self.font))
            preferences(canvas, reply.screen)
            self.assertIn(copy.PREFERENCE_SAVED, ''.join(canvas.strings))
            self.assertIn(copy.PREFERENCE_SAVED, reply.text)
            self.assertEqual((reply.screen.focus, reply.screen.intensity),
                             ('专项', '均衡') if value == '专项' else ('专项', '挑战'))
        data = render_text_image(reply, self.font).getvalue()
        (Path(os.environ['QA_EVIDENCE_DIR'])/'continuous-preference-saved.png').write_bytes(data)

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
