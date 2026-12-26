"""Phrases found on the 330 px contact sheets. Exercise the actual text, controls and drawing calls."""
import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from experience_wardrobe import savings
from taiko_bot.makina.presentation.canvas import Canvas, Fonts
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.qq import parse
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class MobileFeedback(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.room = Room(temp.name, delivered=False)
        self.room.now = ANCHOR + 1200
        self.room.publish(self.room.now - 1)
        self.ask('makina')
        self.font = available_font('/unused')

    def ask(self, command):
        return asyncio.run(self.room.reply(command))

    def picture(self, reply):
        original = Canvas.render
        strings = []

        def draw(canvas, *args, **kwargs):
            strings.extend(canvas.strings)
            return original(canvas, *args, **kwargs)

        with patch.object(Canvas, 'render', draw):
            self.assertTrue(render_text_image(reply, self.font).getvalue().startswith(b'\x89PNG'))
        return '\n'.join(strings)

    def test_empty_album_action_matches_the_available_buttons(self):
        reply = self.ask('makina 个人回忆')
        text = self.picture(reply)
        self.assertNotIn('回忆卡 编号', text)
        self.assertNotIn('个人回忆 皇冠', text)
        self.assertIn('makina 自主练习', text)
        self.assertIn('makina 自主练习', dict(reply.controls).values())
        self.room.practice(2)
        self.assertIn('回忆卡 编号', self.picture(self.ask('makina 个人回忆')))

    def test_quote_has_an_explicit_cost_and_a_different_header_from_the_fitting(self):
        savings(self.room, 400)
        fit = self.ask('makina 试穿 301')
        quote = self.ask('makina 商品 301')
        self.assertEqual(fit.screen.feature.sand, quote.screen.feature.sand)
        self.assertIn('试穿中', self.picture(fit))
        caption = self.picture(quote)
        self.assertIn('核对兑换', caption)
        self.assertNotIn('试穿中', caption)
        self.assertIn('180 星砂，确认兑换后才会扣。', caption)
        self.assertIn(('确认兑换', 'makina 兑换 301'), quote.controls)
        self.assertIn('还剩 220 星砂', self.picture(self.ask('makina 兑换 301')))
        self.assertIn('没有重复扣款', self.picture(self.ask('makina 兑换 301')))
        closet = self.ask('makina 衣橱')
        for copy in (self.picture(closet), closet.text):
            self.assertIn('makina 称号', copy)
        self.assertEqual(parse('makina 称号').page_name, '称号')

    def test_frequent_practice_over_six_months_does_not_imply_an_absence(self):
        for weeks in (0, 12, 13, 2):
            self.room.now += weeks * WEEK
            self.room.practice(2)
            self.ask('makina 结算')
        reply = self.ask('makina 共同经历')
        for copy in (reply.text, self.picture(reply)):
            self.assertIn('至少半年前也练过', copy)
            self.assertNotIn('久别重逢', copy)

    def test_score_keeps_unit_and_closing_punctuation_at_short_line_boundary(self):
        c = Canvas(Fonts(self.font))
        left, value = '这张谱的个人最佳提高了 ', '71,500 分。'
        width = c.measure(left + '71,500', 28)
        self.assertEqual(c.wrap(left + value, 28, 'medium', width), [left.rstrip(), value])

    def test_weekly_letter_keeps_course_and_stars_with_the_title(self):
        from taiko_bot.makina.presentation.correspondence import ROOM
        from taiko_bot.makina.presentation.letter_lines import written_lines
        c = Canvas(Fonts(self.font))
        for name in ('逆风纸飞机', '星空的另一端也有夏天', '一段很长的歌名' * 7, 'M' * 29, 'mini' * 20):
            for course in ('简单谱', '鬼谱', '里谱'):
                meta = f'（{course} · 10★）。'
                heading = f'最想记住的，是1月25日的《{name}》' + meta
                result = '个人最佳从 832,000 到 832,500 分，多了 500 分。'
                rows = list(written_lines(c, heading + result, 33, 'medium', ROOM))
                self.assertTrue(all(c.measure(s, n) <= ROOM and n >= 31 for s, n in rows), rows)
                self.assertTrue(any(meta in s for s, _ in rows), rows)
                self.assertEqual(''.join(s for s, _ in rows), heading + result)
                if name == '逆风纸飞机' and course == '鬼谱':
                    self.assertEqual([s for s, _ in rows], [heading, result])
