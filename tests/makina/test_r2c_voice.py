"""What a player sees after substitution, on delivery and after a failed action."""
import asyncio
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

from experience_r2 import Room
from experience_wardrobe import savings
from scripts.makina import voice_report
from taiko_bot.makina import relationship, release_calendar, voice
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.presentation.companion import allowance
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.reward_weeks import week_start
from test_r2b_bond import Case as BondCase


class Visible(unittest.TestCase):
    def test_complete_book_and_visible_rotations(self):
        book = [text for _, text in voice_report.rendered_book()]
        self.assertEqual(len(voice.BOOK), len(book))
        self.assertEqual(len(book), voice_report.visible_summary(book)['distinct'])
        self.assertNotRegex(''.join(book), r'[{}]')
        for level in (1, 10):
            for scene, words in voice_report.visible_cases(level):
                with self.subTest(level=level, scene=scene):
                    self.assertGreater(len(words), 1)
                    self.assertEqual(voice_report.visible_summary(words)['adjacent'], 0)
                    self.assertNotRegex(''.join(words), r'[{}]')

    def test_deltas_cannot_be_guessed_or_converted_to_judgements(self):
        line = next(iter(voice.SCENES['pb']))
        for value in (None, -1, True, 0.5, '0', '00', '-1', '1,00', '1.5', '1, 000', ' ', '0 分'):
            self.assertEqual(line.render(dict(delta=value)), '', value)
        for value in (1, '34,500', '1,000,000'):
            self.assertIn(str(value), line.render(dict(delta=value)))
        self.assertEqual(voice.pb_scene(999_900, 100), 'pb')
        for scene in ('near', 'tiny_pb', 'pb', 'big_pb', 'attempts'):
            for line in voice.SCENES[scene]:
                self.assertNotRegex(line.text, r'个可|个良|次不可|换.*良|一两个音|小节就能')

    def test_self_selected_and_returning_players_need_evidence(self):
        # A sheet can establish a baseline before the first visible greeting.
        for line in voice.options('hello', {}, 1):
            self.assertNotRegex(line.text, r'先挑一首|第一首|先敲')
        for scene, facts in (('practice', dict(play=True)), ('clear', dict(clear=True)), ('crown', dict(combo=True)),
                             ('perfect', dict(perfect=True)), *((s, dict(delta=100)) for s in ('tiny_pb', 'pb', 'big_pb'))):
            for level in (1, 3, 6, 10):
                self.assertFalse(any('self_chosen' in l.required for l in voice.options(scene, facts, level)))
                own = dict(facts, self_chosen=True)
                self.assertTrue(any('self_chosen' in l.required for l in voice.options(scene, own, level)), scene)
                for title in ('', '很长的曲名' * 20):
                    data = dict(own, title=title)
                    for line in voice.options(scene, data, level):
                        self.assertNotRegex(line.render(data), r'《》|很长的曲名|金合格|推荐目标|清单')
        for line in voice.options('return', dict(days=28), 10):
            self.assertNotRegex(line.text, r'旧目标|上次的目标|没练|没敲|没出勤')
        self.assertTrue(any('old_target' in l.required for l in voice.options('return', dict(days=28, old_target=True), 10)))

    def test_a_record_has_only_its_proven_date_and_measurements(self):
        for scene, facts, unsupported in (
                ('anniversary', dict(years=1, from_record=True), r'年前的今天|见面记录|认识'),
                ('attempts', dict(before='4,000', gap='600'), r'上回差|上次差'),
                ('habit', dict(practised='连打', weeks=2), r'练得多|练得最多|最喜欢'),
                ('month_open', dict(quiet=True), r'没打|没敲|没有新成绩'),
                ('week_letter_open', dict(quiet=True), r'没打|没敲|没有新成绩'),
                ('week_letter_close', dict(next_title='风铃邮局', gap='410'), r'放进(?:练习|下次)清单')):
            lines = voice.options(scene, facts, 10)
            self.assertTrue(lines)
            for line in lines:
                self.assertNotRegex(line.render(facts), unsupported)


class Delivered(BondCase):
    def room(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.w = Room(scratch.name, delivered=False)
        self.w.now = release_calendar.ANCHOR + 3600
        self.w.publish(self.w.now - 60)
        self.send(key='opening')
        return self.w

    def copy(self, key):
        (line,) = self.rows('SELECT copy_id FROM makina_visit WHERE request_key=?', key)[0]
        return voice.INDEX[line] if line else None

    def both(self, reply, line, *, picture=None):
        self.assertIn(line, reply.text)
        strings, original = [], Canvas.render

        def capture(canvas, *args, **kwargs):
            strings.extend(canvas.strings)
            return original(canvas, *args, **kwargs)
        with patch.object(Canvas, 'render', capture):
            render_text_image(reply, available_font('/unused'))
        self.assertIn(''.join((picture or line).split()), ''.join(''.join(strings).split()))

    def test_shopping_rotates_on_delivery_and_checks_success(self):
        w = self.room()
        savings(w, 400)
        failed = []

        async def drop(reply, verify):
            failed.append(reply)
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            asyncio.run(w.reply('makina 商店 装扮', key='dropped', receive=drop))
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE request_key='dropped'"))
        first = self.send('makina 商店 装扮', key='first')
        self.assertEqual(first.text, failed[0].text)
        self.both(first, self.copy('first').text)
        self.assertIsNone(self.send('makina 商店 装扮', key='first'))
        self.send('makina 商店 装扮', key='second')
        self.assertNotEqual(self.copy('first'), self.copy('second'))
        for command, scene in (('收藏目标 304', 'collection_goal'), ('收藏目标 999', ''), ('试穿 301', ''),
                               ('商品 301', ''), ('兑换 301', 'shop_bought'), ('装备 301', 'equipped'),
                               ('卸下 配色', 'equipped'), ('取消收藏目标', '')):
            with self.subTest(command=command):
                reply = self.send('makina ' + command, key=command)
                line = self.copy(command)
                self.assertEqual(line.scene if line else '', scene)
                if line:
                    self.both(reply, reply.screen.feature.line)
                if scene == 'shop_bought':
                    self.assertIn('还剩 220 星砂', reply.text)
                    twice = self.send('makina 兑换 301', key='twice')
                    self.assertIn('没有重复扣款', twice.text)
                    self.assertIsNone(self.copy('twice'))

    def test_autonomous_play_is_acknowledged_without_a_target(self):
        w = self.room()
        w.practice(4)
        home = self.send(key='own')
        self.assertIn('自主练习', home.text)
        self.assertEqual(home.text.count('目标奖励'), 1)
        self.both(home, '加入清单只记下练习计划，不会新增推荐目标。')
        self.assertNotIn('张基础名额已满', home.text)
        line = self.copy('own')
        self.assertEqual(line.scene, 'practice')
        self.assertIn('self_chosen', line.required)
        self.both(home, line.render(dict(play=True, self_chosen=True, title='合成曲 4')))
        bond = self.send('makina 羁绊', key='bond')
        self.assertIn('本周已攒 1/4 点', bond.text)
        self.assertNotIn('没有核实到练习', bond.text)
        self.assertFalse(self.rows('SELECT 1 FROM practice_target'))

    def test_bond_and_new_chart_are_delivered_together_even_after_a_timeout(self):
        for command in ('makina', 'makina 结算'):
            with self.subTest(command=command):
                w = self.room()
                self.week = week_start(w.now)
                self.give(bond=3)
                w.practice(4, high_score=840000)
                sent = []

                async def timeout(reply, verify):
                    verify()
                    sent.append(reply)
                    raise TimeoutError
                with self.assertRaises(TimeoutError):
                    asyncio.run(w.reply(command, key='combined', receive=timeout))
                receipts = "SELECT event_key FROM makina_visit_event WHERE request_key='combined'"
                self.assertFalse(self.rows(receipts))
                paid = self.rows('SELECT * FROM reward ORDER BY id')
                w.now += 30
                retry = self.send(command, key='combined')
                for reply in (sent[0], retry):
                    self.both(reply, '自主练习 · 个人最佳 820,000 → 840,000 分',
                              picture='自主练习\n个人最佳 820,000 → 840,000 分')
                    self.both(reply, '羁绊到 2 级')
                    self.assertIn('合成曲 4', reply.text)
                self.assertIn('本次入账', sent[0].text)
                self.assertNotIn('本次入账', retry.text)
                self.assertNotIn('还没核实', retry.text)
                self.assertEqual(self.rows('SELECT * FROM reward ORDER BY id'), paid)
                keys = [key for key, in self.rows(receipts)]
                self.assertIn('bond/2', keys)
                self.assertEqual(sum(key.startswith('pb/') for key in keys), 1)
                self.assertIsNone(self.send(command, key='combined'))
                self.assertIsNone(self.send(command, key='after').screen.companion.moment)

    def test_a_thirteenth_chart_explains_the_limit_in_text_and_picture(self):
        w = self.room()
        w.practice(*range(1, 12))
        early = self.send('makina 结算', key='eleven')
        self.assertEqual(early.screen.opportunities_used, 11)
        self.assertNotIn('张基础名额已满', early.text)
        w.practice(12)
        full = self.send('makina 结算', key='twelve')
        message = '本周 12 张基础名额已满，进步和回忆照常记录。'
        self.both(full, message)
        plain = replace(full.screen, bonus=None, companion=None)
        self.assertIn('基础奖励已满，新的练习和回忆照常记。', allowance(plain))
        self.assertNotIn('已满', ''.join(allowance(replace(plain, opportunities_limit=0))))
        before = self.rows('SELECT COUNT(*) FROM reward')
        w.practice(13, high_score=924500, full_combo_cnt=1, crown='gold')
        extra = self.send('makina 结算', key='thirteen')
        self.both(extra, message)
        self.assertIn('获得全连皇冠', extra.text)
        self.assertEqual(extra.screen.opportunities_used, 12)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM reward'), before)

    def test_the_fitting_room_quotes_a_shortfall_once_in_each_medium(self):
        w = self.room()
        savings(w, 400)
        for key, command in enumerate(('试穿 304', '收藏目标 304', '收藏目标', '收藏目标')):
            reply = self.send('makina ' + command, key=f'fit/{key}')
            printed, render = [], Canvas.render

            def capture(canvas, *args, **kwargs):
                printed.extend(canvas.strings)
                return render(canvas, *args, **kwargs)
            with patch.object(Canvas, 'render', capture):
                render_text_image(reply, available_font('/unused'))
            for output in (reply.text, ''.join(printed)):
                self.assertEqual(output.count('500 星砂'), 1)
                self.assertIn('最近 4 个完整周', output)
                self.assertNotIn('先试穿看看', output)

    def test_nickname_has_its_own_line_but_no_name_on_the_receipt(self):
        self.world()
        self.start(self.week)
        self.give(bond=8)
        self.assertFalse(relationship.check_name('默认')[0])
        for key, name, scene in (('save', '小夏', 'nickname'), ('reset', '默认', 'nickname_off')):
            reply = self.send('makina 称呼 ' + name, key=key)
            line = self.copy(key)
            self.assertEqual(line.scene, scene)
            self.both(reply, line.render(dict(name=name)))
        self.assertNotIn('小夏', str(self.rows('SELECT * FROM makina_visit')))
        self.send('makina 称呼 @所有人', key='blocked')
        self.assertIsNone(self.copy('blocked'))
