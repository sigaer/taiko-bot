"""Player-visible caps and actual purchases, with no external account, catalog or clock."""
import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from experience_r2c_capture import _inspect
from experience_r2c_world import Studio
from experience_wardrobe import savings
from taiko_bot.makina import collection, voice
from taiko_bot.makina import wardrobe_catalog as shelf
from taiko_bot.makina.collection_catalog import TITLES
from taiko_bot.makina.ledger import credit
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.theme import ThemeDisplay
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reward_weeks import week_start

PAID_TITLES = tuple(t for t in TITLES if t.price)
ALL_GOODS = {t.id: t.price for t in (*PAID_TITLES, *shelf.ITEMS) if t.price}
COMPLETE = '在售商品已全部集齐'


class LastStage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.room = Studio(temp.name, '小空')
        self.ask('')

    def ask(self, page):
        reply = asyncio.run(self.room.say(('makina ' + page).strip()))
        actions = [action for _, action in reply.controls]
        self.assertLessEqual(len(actions), 10, page)
        self.assertEqual(len(set(actions)), len(actions), page)
        for action in actions:
            if action.startswith('makina'):
                self.assertNotEqual(parse(action).page_name, '用法', action)
        return reply

    def visible(self, reply):
        strings = []
        original = Canvas.render

        def check(canvas, height, *args, **kwargs):
            _inspect(reply.screen.page, canvas, height)
            strings.extend(canvas.strings)
            return original(canvas, height, *args, **kwargs)

        with patch.object(Canvas, 'render', check):
            self.assertTrue(render_text_image(reply, available_font('/unused')).getvalue().startswith(b'\x89PNG'))
        return reply.text, ''.join(strings)

    def buy(self, number):
        quote = self.ask(f'商品 {number}')
        self.assertIn(('确认兑换', f'makina 兑换 {number}'), quote.controls)
        self.assertIn('兑换成功', self.ask(f'兑换 {number}').text)

    def assets(self):
        player = self.room.fx.player
        with self.room.engine.ledger.snapshot() as db:
            inventory, _ = collection.holdings(db, player)
            purchases = dict(db.execute('SELECT item_id,price FROM purchase WHERE player=?', (player,)))
            return inventory, purchases, collection.available_sand(db, player)

    def test_growth_and_bond_do_not_assume_the_other_is_also_maxed(self):
        for exp, bond in ((8500, 0), (0, 145)):
            with self.subTest(exp=exp, bond=bond), self.room.branch():
                with self.room.engine.ledger.transaction() as db:
                    credit(db, self.room.fx.player, dict(week=week_start(self.room.now)), self.room.engine.rules,
                           'Fixture', 'opening', self.room.now, '', '', exp=exp, bond=bond)
                self.room.play((1,))
                self.ask('结算')
                growth, stage = self.ask('成长'), self.ask('羁绊')
                if exp:
                    self.assertEqual(growth.controls[0][1], 'makina 成长礼物')
                    self.assertNotIn('makina 成长', dict(growth.controls).values())
                    self.assertIn('15/20', self.ask('成长礼物').text)
                    for copy in self.visible(growth):
                        self.assertIn('已满级', copy)
                        self.assertIn('makina 成长礼物', copy)
                        self.assertNotIn('本级经验', copy)
                    self.assertIn('下一阶段', stage.text)
                else:
                    self.assertIn('本级经验', growth.text)
                    self.assertEqual(stage.controls[0][1], 'makina 故事 10')
                    self.assertIn('第 10 篇', self.ask('故事 10').text)
                    for copy in self.visible(stage):
                        self.assertIn('最后一个阶段', copy)
                        self.assertIn('makina 故事 10', copy)
                        for instruction in ('下一阶段', '再攒', '多得 1 点'):
                            self.assertNotIn(instruction, copy)
                    self.assertEqual(stage.screen.feature.week.value, 1)
        for level in range(1, 11):
            options = voice.options('level_up', dict(level=30, milestone=True, top=True), level)
            self.assertTrue(options)
            self.assertTrue(all('top' in line.required for line in options))

    def test_current_set_permanent_titles_and_the_next_opening(self):
        # A prior balance isolates the first seasonal boundary from the earning timeline tested below.
        savings(self.room, 15000, weeks=150)
        self.ask('收藏目标 300')
        self.buy(300)
        hall = self.ask('商店 装扮')
        self.assertEqual(hall.controls[0][1], 'makina 主题')
        for copy in self.visible(hall):
            self.assertIn('本季已集齐', copy)
            self.assertNotIn(COMPLETE, copy)
        self.assertEqual(self.ask('主题').controls[0][1], 'makina 装备 300')
        self.ask('装备 300')
        self.assertEqual(self.ask('主题').controls[0][1], 'makina 衣橱')
        for item in shelf.PERMANENT:
            self.buy(item.number)
        self.assertEqual(self.ask('商店 装扮').controls[0][1], 'makina 商店')
        for title in PAID_TITLES[:-1]:
            self.buy(title.number)
        self.assertNotIn('常驻称号已集齐', self.ask('商店').text)
        self.assertNotIn(COMPLETE, self.ask('收藏目标').text)
        self.buy(PAID_TITLES[-1].number)
        before = self.assets()
        self.assertEqual(len(before[1]), 33)
        self.assertEqual(before[2], 15000 - sum(before[1].values()))
        for page in ('商店 装扮', '收藏目标', '取消收藏目标', '收藏目标', '收藏目标 304'):
            reply = self.ask(page)
            self.assertEqual(reply.controls[0][1], 'makina 衣橱')
            for copy in self.visible(reply):
                self.assertIn(COMPLETE, copy)
                for prompt in ('再选一件', '换一件当目标', '再挑一件', '慢慢攒', '还没有选'):
                    self.assertNotIn(prompt, copy)
        for page in ('商店', '商店 2', '商店 3'):
            reply = self.ask(page)
            self.assertEqual(reply.controls[0][1], 'makina 称号')
            for copy in self.visible(reply):
                self.assertIn('常驻称号已集齐', copy)
                self.assertNotIn('确认后再兑换', copy)
        for page in ('衣橱', '商店 装扮', '商店 配色'):
            self.assertNotIn('makina 收藏目标', dict(self.ask(page).controls).values())
        for slot in self.ask('衣橱').screen.feature.slots:
            self.assertEqual(slot.total, sum(i.kind == shelf.CATEGORIES[slot.name] and i.theme <= 1 for i in shelf.ITEMS))
        self.assertIn('主题还没开始', self.ask('收藏目标 310').text)
        self.assertIn('没有扣款', self.ask('兑换 310').text)
        self.room.now = shelf.THEMES[1].start - 30
        self.assertIn(COMPLETE, self.ask('商店 装扮').text)
        hall = self.ask('商店 装扮')
        self.assertEqual(self.room.now, shelf.THEMES[1].start)
        self.assertIn('樱色鼓点', hall.text)
        self.assertNotIn(COMPLETE, hall.text)
        self.assertIn('makina 收藏目标', dict(hall.controls).values())
        self.assertEqual(self.ask('收藏目标').controls[0][1], 'makina 商品 310')
        self.assertEqual(self.assets(), before)
        self.buy(310)
        self.assertEqual(self.assets()[2], before[2] - shelf.THEMES[1].bundle.price)
        self.assertIn(COMPLETE, self.ask('商店 装扮').text)

    def test_a_missing_archive_title_survives_the_season_boundary(self):
        savings(self.room, 16000, weeks=160)
        for item in (*shelf.PERMANENT, *PAID_TITLES, *shelf.THEMES[0].parts[:-1]):
            self.buy(item.number)
        current = self.ask('商店 装扮')
        self.assertIn('已收藏 5/6', current.text)
        self.assertEqual(current.controls[0][1], 'makina 主题')
        self.room.now = shelf.THEMES[1].start
        self.buy(310)
        hall = self.ask('商店 装扮')
        self.assertNotIn(COMPLETE, hall.text)
        self.assertEqual(hall.controls[0][1], 'makina 档案商店')
        self.assertIn('已收藏 5/6', self.ask('档案商店').text)
        before = self.assets()[2]
        self.buy(300)
        self.assertEqual(self.assets()[2], before - shelf.THEMES[0].parts[-1].price)
        self.assertIn(COMPLETE, self.ask('商店 装扮').text)

    def test_all_five_sets_and_every_other_item_from_self_selected_play_only(self):
        for week in range(211):
            if week:
                self.room.day(week * 7)
            self.room.play(range(1, 13), 820000 + week * 100)
            self.ask('结算')
        before = self.room.totals()
        self.assertEqual((before['level'], before['targets'], before['plays'], before['sand']), (30, 0, 2532, 18985))
        self.assertIn('羁绊 10 级', self.ask('羁绊').text)
        self.assertIn('20/20', self.ask('成长礼物').text)
        self.ask('收藏目标 300')
        gifts, _, balance = self.assets()
        for item in (*shelf.PERMANENT, *PAID_TITLES, *shelf.BUNDLES):
            self.buy(item.number)
        after = self.assets()
        self.assertEqual(after[1], ALL_GOODS)
        self.assertEqual(set(after[0]) - set(gifts), set(ALL_GOODS))
        self.assertEqual((len(after[1]), sum(after[1].values()), after[2]), (57, 18960, balance - 18960))
        for page in ('档案商店', '主题', '商店 装扮', '衣橱', '收藏目标'):
            reply = self.ask(page)
            self.assertNotIn('makina 主题', dict(reply.controls).values())
            if page in ('商店 装扮', '收藏目标'):
                self.assertIn(COMPLETE, reply.text)
                self.assertEqual(reply.controls[0][1], 'makina 衣橱')
        self.assertIn('暖雪围巾', self.ask('试穿 304').text)
        self.assertEqual(self.ask('衣橱').screen.theme, ThemeDisplay())
        for _ in range(2):
            wearing = self.ask('装备 300')
            self.assertEqual(wearing.screen.theme.outfit, 'winter_outfit')
            self.assertEqual(wearing.controls[0], ('返回主页', 'makina'))
            self.assertIn(('全部卸下', 'makina 卸下 全部'), wearing.controls)
            self.assertIn('没有重复扣款', self.ask('兑换 300').text)
        for _ in range(2):
            self.assertEqual(self.ask('卸下 全部').screen.theme, ThemeDisplay())
        self.assertEqual(self.assets(), after)
        self.room.day(211 * 7)
        self.room.play((13,), 993000, combo=True)
        self.assertIn('全连', self.ask('结算').text)
        # Charts 2, 10 and 12 were still below their historical best. This is the tenth distinct new PB.
        expected = after[0] | {'score_recorder': self.room.now}
        self.assertEqual(self.assets(), (expected, ALL_GOODS, 35))
        self.ask('结算')
        final = self.room.totals()
        self.assertEqual((final['plays'], final['targets'], final['sand'], final['purchases']), (2533, 0, 35, 57))
        self.assertEqual(final['memories'], before['memories'] + 1)
        self.assertEqual(self.assets(), (expected, ALL_GOODS, 35))
        self.assertIn(COMPLETE, self.ask('商店 装扮').text)
