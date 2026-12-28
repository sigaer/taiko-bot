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
        self.assertIn('翻开回忆', self.picture(self.ask('makina 个人回忆')))

    def test_every_locked_gift_matches_the_gift_page_and_leads_to_it(self):
        from taiko_bot.makina import bond_catalog, wardrobe_catalog

        gifts = self.ask('makina 成长礼物')
        for entry in bond_catalog.GIFTS:
            with self.subTest(gift=entry.item):
                item = wardrobe_catalog.BY_ID[entry.item]
                label = ('羁绊' if entry.track == 'bond' else '成长') + f' {entry.level} 级'
                self.assertIn(f'「{entry.name}」 · {label}', gifts.text)
                reply = self.ask(f'makina 商品 {item.number}')
                self.assertEqual(reply.controls[0], ('成长礼物', 'makina 成长礼物'))
                for copy in (reply.text, self.picture(reply)):
                    self.assertIn(label + '礼物', copy)
                    self.assertIn('不在商店出售', copy)
                    self.assertNotIn('确认兑换', copy)
                    self.assertNotIn('设为目标', copy)

    def test_every_season_links_to_its_own_theme_including_future_pieces(self):
        from taiko_bot.makina import wardrobe_catalog

        for theme in wardrobe_catalog.THEMES:
            button = ('查看主题', f'makina 主题 {theme.number}')
            for item in (theme.bundle, *theme.parts):
                with self.subTest(number=item.number):
                    reply = self.ask(f'makina 商品 {item.number}')
                    self.assertEqual(reply.controls.count(button), 1)
                    if self.room.now < theme.start:
                        self.assertEqual(reply.controls[0], button)
                        self.assertNotIn('确认兑换', dict(reply.controls))
                        if item == theme.bundle:
                            self.assertIn(button[1], self.picture(reply))
            self.assertIn(theme.name, self.ask(button[1]).text)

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
        owned = self.ask('makina 商品 301')
        for copy in (self.picture(owned), owned.text):
            self.assertIn('已经在收藏里', copy)
            self.assertNotIn('当目标', copy)
        self.assertNotIn('确认兑换', dict(owned.controls))
        self.assertNotIn('还没扣星砂', self.picture(owned))
        again = self.ask('makina 兑换 301')
        for copy in (self.picture(again), again.text):
            self.assertIn('没有重复扣款', copy)
            self.assertIn('还剩 220 星砂', copy)
            self.assertEqual(copy.count('扣'), 1)
            self.assertEqual(copy.count('220'), 1)
        closet = self.ask('makina 衣橱')
        for copy in (self.picture(closet), closet.text):
            self.assertIn('makina 称号', copy)
        self.assertIn('选择装扮或称号', closet.text)
        self.assertNotIn('称号请发', closet.text)
        self.assertIn(('称号', 'makina 称号'), closet.controls)
        self.assertEqual(parse(dict(closet.controls)['称号']).page_name, '称号')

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
