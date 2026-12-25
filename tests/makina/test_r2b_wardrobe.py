"""Cosmetics: exact prices and ownership, atomic sets, one slot per kind, readable palettes and complete replies."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from experience_r2 import Room
from experience_wardrobe import savings, savings_more
from taiko_bot.makina import collection, wardrobe
from taiko_bot.makina import wardrobe_catalog as shelf
from taiko_bot.makina.collection_catalog import TITLES
from taiko_bot.makina.ledger import Ledger
from taiko_bot.makina.presentation import art, canvas, parts
from taiko_bot.makina.presentation import wardrobe as view
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.theme import PALETTES, ThemeDisplay, contrast, tint
from taiko_bot.makina.qq import Command, parse
from taiko_bot.makina.r2_schema import migrate_r2
from taiko_bot.makina.reward_weeks import WEEK, week_start

SEASON = shelf.THEMES[0]
NOW = SEASON.start + 3 * 86400
GRANT = SimpleNamespace(player_id='p')


class Trade(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.ledger = Ledger(Path(scratch.name, 'wardrobe.sqlite'))
        with self.ledger.transaction() as c:
            migrate_r2(c)
            c.execute("INSERT INTO player VALUES('p',?,'{}','{}')", (NOW - 8 * WEEK,))
            c.execute("INSERT INTO profile(player) VALUES('p')")

    def income(self, sand, week=None):
        week = week_start(NOW) if week is None else week
        with self.ledger.transaction() as c:
            c.execute("INSERT INTO cycle VALUES('p',?,?,?,'{}','{}','{}',0,NULL) ON CONFLICT(player,week) DO NOTHING",
                      (week, week + WEEK, week + WEEK))
            c.execute("INSERT INTO reward(player,week,kind,entitlement,exp,sand,bond,at,reason,reference,rule_version,"
                      "normalization_version) VALUES('p',?,'WeeklyTier','x',0,?,0,1,'','','','')", (week, sand))

    def do(self, verb, number, now=NOW):
        with self.ledger.transaction() as c:
            return collection.act(c, 'p', verb, number, now)

    def buy(self, number, now=NOW):
        self.assertEqual(self.do('quote', number, now), 'confirm')
        self.assertEqual(self.do('purchase', number, now), 'purchased')

    def give(self, *names):
        with self.ledger.transaction() as c:
            for name in names:
                c.execute("INSERT INTO inventory_entitlement VALUES('p',?,1,'bond/4')", (name,))

    def read(self, query, *params):
        with self.ledger.transaction() as c:
            return [tuple(row) for row in c.execute(query, params)]

    def sand(self):
        with self.ledger.transaction() as c:
            return collection.available_sand(c, 'p')

    def look(self):
        with self.ledger.transaction() as c:
            return wardrobe.equipped(c, 'p')

    def test_a_set_charges_missing_pieces_once_at_their_own_prices(self):
        self.income(3000)
        self.buy(301)
        self.assertEqual(self.do('quote', 300), 'confirm')
        self.assertEqual(self.read('SELECT item_id,price,catalog_version FROM purchase_quote'),
                         [('theme_1', 2040 - 180, 'wardrobe/1')])
        # Ownership changed after the quote: ask again instead of charging the old total.
        with self.ledger.transaction() as c:
            collection.trade(c, 'p', shelf.BY_NUMBER[303], 'quote', NOW)
            collection.trade(c, 'p', shelf.BY_NUMBER[303], 'purchase', NOW)
            c.execute("INSERT INTO purchase_quote VALUES('p','theme_1',1860,'wardrobe/1')")
        before = self.sand()
        self.assertEqual(self.do('purchase', 300), 'review')
        self.assertEqual(self.sand(), before)
        self.buy(300)
        rows = self.read('SELECT item_id,price FROM purchase ORDER BY id')
        self.assertEqual(len(rows), 6)
        self.assertEqual(dict(rows), {part.id: part.price for part in SEASON.parts})
        self.assertEqual(self.sand(), 3000 - 2040)
        self.assertEqual((self.do('purchase', 300), self.do('purchase', 302), self.do('quote', 300)), ('owned',) * 3)
        self.assertEqual(self.sand(), 3000 - 2040)
        self.assertEqual(self.read("SELECT COUNT(*) FROM inventory_entitlement i JOIN purchase p "
                                   "ON i.player=p.player AND i.item_id=p.item_id AND i.source_reference='purchase/'||p.id"), [(6,)])

    def test_repeated_and_concurrent_confirmation_charges_once(self):
        self.income(5000)
        self.assertEqual(self.do('quote', 300), 'confirm')
        with ThreadPoolExecutor(4) as pool:
            outcomes = list(pool.map(lambda _: self.do('purchase', 300), range(8)))
        self.assertEqual((outcomes.count('purchased'), outcomes.count('owned')), (1, 7))
        self.assertEqual(self.sand(), 5000 - 2040)

    def test_a_failed_piece_rolls_the_whole_set_back(self):
        self.income(3000)
        self.do('quote', 300)
        with self.ledger.transaction() as c:
            c.execute("CREATE TRIGGER fault BEFORE INSERT ON inventory_entitlement WHEN NEW.item_id='winter_outfit' "
                      "BEGIN SELECT RAISE(ABORT,'inventory failed'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.do('purchase', 300)
        self.assertEqual((self.sand(), self.read('SELECT * FROM purchase')), (3000, []))
        with self.ledger.transaction() as c:
            c.execute('DROP TRIGGER fault')
        self.assertEqual(self.do('purchase', 300), 'purchased')

    def test_shortfall_gifts_unknown_items_and_seasons(self):
        self.income(179)
        self.assertEqual((self.do('quote', 301), self.do('purchase', 301), self.do('quote', 300)), ('insufficient',) * 3)
        self.assertEqual((self.do('quote', 201), self.do('purchase', 214)), ('gift', 'gift'))
        self.assertEqual((self.do('quote', 299), self.do('quote', 10)), ('missing', 'missing'))
        self.assertEqual((self.do('quote', 311), self.do('quote', 310)), ('upcoming', 'upcoming'))
        self.assertEqual(self.do('purchase', 301), 'insufficient')
        self.income(1, week_start(NOW) - WEEK)
        self.assertEqual(self.do('purchase', 301), 'review')
        # A theme keeps its price in the archive, any number of seasons later.
        later = shelf.THEMES[-1].end + 40 * WEEK
        self.buy(301, later)
        self.assertEqual((self.sand(), shelf.current(later)), (0, None))

    def test_each_slot_equips_replaces_and_clears_independently(self):
        for number in (201, 300, 304):
            self.assertEqual(self.do('equip', number), 'unowned')
        self.assertEqual(self.look(), ThemeDisplay())
        self.give(*(gift.id for gift in shelf.GIFTS), 'winter_title_night', 'winter_palette', 'winter_outfit')
        for item in shelf.GIFTS:
            self.assertEqual(self.do('equip', item.number), 'worn')
            self.assertEqual(getattr(self.look(), item.kind), item.id)
        before = self.look()
        self.assertEqual(before, ThemeDisplay('gift_palette_dusk', 'bond_background_promise', 'bond_frame_together',
                                              'bond_expression_smile', 'bond_outfit_memorial'))
        # A set changes only the pieces that are owned.
        self.assertEqual(self.do('equip', 300), 'worn')
        self.assertEqual(self.look(), replace(before, palette='winter_palette', outfit='winter_outfit'))
        self.assertEqual(self.read('SELECT * FROM equipped_title'), [])
        self.assertEqual(self.do('equip', 305), 'equipped')
        self.assertEqual(self.read('SELECT item_id FROM equipped_title'), [('winter_title_night',)])

        def off(name):
            with self.ledger.transaction() as c:
                return wardrobe.act(c, GRANT, parse('makina 卸下 ' + name), NOW)
        for name, slot in shelf.CATEGORIES.items():
            self.assertEqual((off(name), off(name)), ('taken_off', 'bare'))
            self.assertEqual(getattr(self.look(), slot), '')
        self.do('equip', 201)
        self.assertEqual((off('全部'), self.look()), ('taken_off', ThemeDisplay()))
        self.assertEqual(len(self.read('SELECT * FROM inventory_entitlement')), 17)

    def goal(self, text):
        with self.ledger.transaction() as c:
            return wardrobe.act(c, GRANT, parse('makina ' + text), NOW)

    def test_goal_estimate_needs_two_weeks_of_income_and_states_its_basis(self):
        self.assertEqual(self.goal('收藏目标 304'), 'goal_saved')
        self.assertEqual((self.goal('收藏目标 201'), self.goal('收藏目标 999'), self.goal('收藏目标 10')),
                         ('gift', 'missing', 'missing'))
        week = week_start(NOW)

        def facts():
            with self.ledger.transaction() as c:
                income = wardrobe.recent_income(c, 'p', NOW)
                return income, collection.available_sand(c, 'p')
        self.assertIsNone(facts()[0])
        self.income(500, week)  # the running week is not evidence yet
        self.income(60, week - WEEK)
        self.assertIsNone(facts()[0])
        self.income(40, week - 3 * WEEK)
        self.income(9000, week - 6 * WEEK)
        self.assertEqual(facts()[0], (100, 4))
        text, basis = wardrobe._estimate(76, (100, 4))
        self.assertEqual(text, '大约还要 4 周')
        self.assertIn('最近 4 个完整周共得 100 星砂', basis)
        self.assertEqual(wardrobe._estimate(76, None)[0], '')
        self.assertEqual(wardrobe._estimate(9000, (100, 4))[0], '大约要一年以上')

    def test_home_hint_follows_the_goal(self):
        def hints(inventory, sand):
            with self.ledger.transaction() as c:
                return list(wardrobe.hints(c, GRANT, dict(inventory=inventory, available_sand=sand), NOW))
        self.assertEqual(hints({}, 0), [])
        self.goal('收藏目标 304')
        self.assertIn('674/900', hints({}, 674)[0].text)
        self.assertEqual(hints({}, 900)[0].command, 'makina 商品 304')
        self.assertEqual(hints({'winter_outfit': 1}, 900), [])
        self.assertEqual(self.goal('取消收藏目标'), 'goal_cleared')
        self.assertEqual(hints({}, 900), [])


class Catalogue(unittest.TestCase):
    def test_published_numbers_prices_and_gifts(self):
        self.assertEqual(len(shelf.BY_NUMBER), len(shelf.ITEMS) + len(shelf.BUNDLES))
        self.assertEqual(len(shelf.BY_ID), len(shelf.ITEMS))
        self.assertFalse(set(shelf.BY_ID) & {title.id for title in TITLES})
        self.assertTrue(min(shelf.BY_NUMBER) > max(title.number for title in TITLES))
        self.assertEqual({item.id for item in shelf.GIFTS}, {
            'gift_palette_mint', 'gift_frame_first', 'gift_background_stage', 'gift_palette_dusk', 'gift_expression_wink',
            'gift_frame_drum', 'gift_background_night', 'gift_outfit_ribbon', 'gift_background_honor',
            'bond_background_dawn', 'bond_frame_together', 'bond_expression_smile', 'bond_background_promise',
            'bond_outfit_memorial'})
        ranges = dict(palette=(120, 300), background=(300, 600), frame=(200, 500), expression=(300, 600),
                      outfit=(800, 1500), title=(30, 150), bundle=(1500, 2500))
        for item in (*shelf.ITEMS, *shelf.BUNDLES):
            if item.price is not None:
                low, high = ranges[item.kind]
                self.assertTrue(low <= item.price <= high, item)
        for before, after in zip(shelf.THEMES, shelf.THEMES[1:]):
            self.assertEqual(before.end, after.start)
            self.assertEqual(week_start(after.start), after.start)
        self.assertGreaterEqual(len(shelf.THEMES), 4)

    def test_every_item_has_art_in_its_slot(self):
        tables = dict(palette=PALETTES, background=art.SCENES, frame=art.FRAMES, expression=art.EXPRESSIONS,
                      outfit=art.OUTFITS)
        for kind, table in tables.items():
            self.assertEqual(set(table), {item.id for item in shelf.ITEMS if item.kind == kind})


class Look(unittest.TestCase):
    TEXT = (('INK', 'GROUND'), ('INK', 'CARD'), ('INK', 'MINT'), ('BODY', 'GROUND'), ('BODY', 'CARD'), ('BODY', 'NEUTRAL'),
            ('MUTED', 'GROUND'), ('MUTED', 'CARD'), ('TEAL', 'GROUND'), ('TEAL', 'CARD'), ('TEAL', 'MINT'), ('TEAL', 'TRACK'),
            ('CARD', 'TEAL'), ('HERO_TEXT', 'TEAL'), ('HERO_MUTED', 'TEAL'), ('SAND_TEXT', 'CARD'), ('SAND_TEXT', 'GROUND'),
            ('SAND_INK', 'SAND_TINT'), ('CORAL_INK', 'CORAL_TINT'))

    def test_every_palette_keeps_text_readable(self):
        for palette in ('', *PALETTES):
            for front, back in self.TEXT:
                pair = [tint(palette, getattr(canvas, name)) for name in (front, back)]
                self.assertGreaterEqual(contrast(*pair), 4.5, (palette, front, back, pair))
        self.assertEqual(tint('palette_rose', canvas.SAND), canvas.SAND)
        self.assertEqual(tint('unknown', canvas.TEAL), canvas.TEAL)

    def test_no_scene_is_lighter_than_the_plain_hero_behind_its_text(self):
        for name in art.SCENES:
            for palette in ('', 'spring_palette'):
                color = tint(palette, canvas.TEAL)
                left = art.scene(name, color, 380).crop((0, 0, art.SAFE, 380))
                limits = [high for _, high in left.getextrema()]
                self.assertTrue(all(high <= limit for high, limit in zip(limits, art.rgb(color))), name)

    def test_default_look_is_the_original_drawing_and_frames_leave_the_text_alone(self):
        self.assertIs(art.portrait(), art.base())
        self.assertIs(art.dress(parts.makina(), ThemeDisplay()), art.base())
        self.assertIsNot(art.dress(parts.makina(), ThemeDisplay(outfit='winter_outfit')), art.base())
        for name in art.FRAMES:
            c = canvas.Canvas(None)
            c.rect(0, 0, 900, 500, canvas.CARD, 36)
            plain = c.raster(900, 500, scale=1)
            art.frame(c, (0, 0, 900, 500), name)
            framed = c.raster(900, 500, scale=1)
            room = art.FRAME_ROOM
            inside = (room, room, 900 - room, 500 - room)
            self.assertEqual(framed.crop(inside).tobytes(), plain.crop(inside).tobytes(), name)
            self.assertNotEqual(framed.tobytes(), plain.tobytes())

    def test_commissioned_art_takes_over_only_at_the_listed_size(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root, patch.object(art, 'ASSETS', Path(root)):
            Path(root, 'wardrobe').mkdir()
            name = 'portrait.expression_focus.base'
            for size, found in (((64, 64), False), (art.MANIFEST[name], True)):
                Image.new('RGBA', size, '#123456').save(Path(root, 'wardrobe', name + '.png'))
                self.assertEqual(art.official(name) is not None, found)
            self.assertIsNone(art.official('winter_background'))


class Grammar(unittest.TestCase):
    def test_new_commands_leave_the_old_ones_alone(self):
        for text, page, verb, number, preference, index in (
                ('衣橱', '衣橱', 'view', None, None, 1), ('衣橱 配色 2', '衣橱', 'view', None, '配色', 2),
                ('商店 背景', '装扮商店', 'view', None, '背景', 1), ('商店 装扮', '装扮商店', 'view', None, None, 1),
                ('试穿 301 #202', '试穿', 'view', 301, '301 202', 1), ('卸下 服装', '卸下', 'r2.takeoff', None, '服装', 1),
                ('收藏目标', '收藏目标', 'view', None, None, 1), ('收藏目标 304', '收藏目标', 'r2.goal', 304, None, 1),
                ('取消收藏目标', '取消收藏目标', 'r2.goal_clear', None, None, 1), ('主题 2', '主题', 'view', 2, None, 1),
                ('档案商店', '档案商店', 'view', None, None, 1), ('商店 2', '商店', 'view', None, None, 2),
                ('商店 称号', '商店', 'view', None, None, 1), ('商品 301', '商品', 'quote', 301, None, 1),
                ('卸下 称号', '卸下称号', 'unequip', None, None, 1)):
            self.assertEqual(parse('makina ' + text), Command(page, verb, number, index, preference), text)
        for text in ('卸下 帽子', '试穿 1 2 3 4 5 6', '商店 帽子', '主题 冬'):
            self.assertEqual(parse('makina ' + text).page_name, '用法', text)


class Pages(unittest.TestCase):
    """The real command path: settle, act, attach, project, render."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.world = Room(temp.name)
        self.world.now = shelf.THEMES[0].start + 34*3600
        self.reply('makina')
        self.font = available_font('/unused')

    def reply(self, command):
        return asyncio.run(self.world.reply(command))

    def check(self, command, *expected):
        reply = self.reply(command)
        for text in expected:
            self.assertIn(text, reply.text, command)
        self.assertLessEqual(len(reply.controls), 10, command)
        self.assertEqual(len({value for _, value in reply.controls}), len(reply.controls), command)
        for label, action in reply.controls:
            self.assertNotEqual(parse(action).page_name, '用法', action)
            self.assertLessEqual(len(label), 12, label)
        if reply.card:
            with Image.open(BytesIO(render_text_image(reply, self.font).getvalue())) as image:
                self.assertEqual(image.width, 1040)
        return reply

    def test_browse_preview_buy_wear_and_take_off(self):
        savings(self.world, 400)
        self.check('makina 商店', '星砂商店')
        self.check('makina 商店 装扮', '冬日暖雪', '120～260 星砂')
        for name in shelf.CATEGORIES:
            self.check('makina 商店 ' + name, '可用星砂')
        self.check('makina 商店 配色 99', '第 2/2 页')
        self.check('makina 衣橱', '原来的样子')
        self.check('makina 衣橱 表情', '还没有收藏表情')
        self.check('makina 收藏目标', '还没有选')
        shown = self.check('makina 试穿 304', '还差 500 星砂', '大约还要 5 周', '最近 4 个完整周')
        self.assertEqual(shown.screen.feature.look, ThemeDisplay(outfit='winter_outfit'))
        self.check('makina 收藏目标 304', '记下这件收藏目标了')
        self.assertIn(('makina 收藏目标'), str(self.reply('makina').screen.hints))
        quote = self.check('makina 商品 301', '兑换后还剩 220 星砂', '确认请发送「makina 兑换 301」')
        self.assertIn(('确认兑换', 'makina 兑换 301'), quote.controls)
        self.check('makina 兑换 301', '兑换成功')
        self.check('makina 兑换 301', '没有重复扣款')
        worn = self.check('makina 装备 301', '已经换上了')
        self.assertEqual(worn.screen.theme.palette, 'winter_palette')
        # Mixing previews on top of what is worn, and every other page follows the palette.
        mixed = self.check('makina 试穿 251 231', '鼓点涟漪', '专注')
        self.assertEqual(mixed.screen.feature.look,
                         ThemeDisplay('winter_palette', 'background_ripple', '', 'expression_focus', ''))
        home = self.reply('makina')
        self.assertEqual(home.screen.theme, ThemeDisplay('winter_palette'))
        self.assertNotEqual(render_text_image(home, self.font).getvalue(), render_text_image(
            replace(home, screen=replace(home.screen, theme=ThemeDisplay())), self.font).getvalue())
        self.check('makina 衣橱 配色', '使用中')
        self.check('makina 卸下 配色', '已卸下配色')
        self.assertEqual(self.reply('makina').screen.theme, ThemeDisplay())

    def test_sets_titles_themes_archive_and_errors(self):
        savings(self.world, 400)
        savings_more(self.world)
        self.check('makina 主题', '第 1 季 · 本季主题', '已收藏 0/6', '原价合计 2040 星砂')
        self.check('makina 商品 300', '2040 星砂')
        self.check('makina 兑换 300', '兑换成功')
        self.check('makina 主题', '已收藏 6/6', '已经齐了')
        self.assertEqual(self.check('makina 装备 300', '已经换上了').screen.theme,
                         ThemeDisplay('winter_palette', 'winter_background', 'winter_frame', '', 'winter_outfit'))
        self.check('makina 装备 305', '已经换上了')
        self.check('makina 背包', '雪夜鼓手', '主题收藏')
        self.assertIn('当前称号 · 雪夜鼓手', self.reply('makina 成长').text)
        self.check('makina 主题 2', '即将开始')
        self.check('makina 商品 311', '主题还没开始')
        self.check('makina 档案商店', '还没有换季的主题', '樱色鼓点')
        self.check('makina 商品 201', '不在商店出售')
        self.check('makina 装备 213', '还没有收藏')
        self.check('makina 试戴 304', '暖雪围巾')
        for command in ('makina 试穿 999', 'makina 主题 9', 'makina 商品 999'):
            self.assertIsNone(self.check(command, '没找到这件收藏').card)
        # Titles below 201 keep their own pages.
        self.check('makina 商品 1', '称号详情')
        self.check('makina 兑换 1', '兑换成功！称号')
        self.world.now = SEASON.end + 3600
        self.check('makina 档案商店', '冬日暖雪', '已经集齐')
        self.check('makina 主题', '樱色鼓点')

    def test_equipped_frame_reaches_the_memory_page(self):
        reply = self.reply('makina 回忆')
        memory = replace(self.reply('makina 商店').screen, page='memory_detail', collection=replace(
            reply.screen.collection, memories=(view.MemoryDisplay(1, '名', '2026-12-22', '记', '', ''),)))
        from taiko_bot.makina.presentation import render
        plain = render_text_image(render(memory), self.font).getvalue()
        framed = render_text_image(render(replace(memory, theme=ThemeDisplay(frame='winter_frame'))), self.font).getvalue()
        self.assertNotEqual(plain, framed)


class Report(unittest.TestCase):
    def test_economy_report_is_reproducible(self):
        from scripts.makina.simulate_wardrobe import report
        path = Path(__file__).resolve().parents[2] / 'reports/makina/r2-round2-economy.md'
        self.assertEqual(path.read_text(encoding='utf-8'), report())
