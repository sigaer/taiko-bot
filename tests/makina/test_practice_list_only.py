"""The practice list is the whole surface: no numbers, no per-practice page, no pinning."""
import json
import os
import sqlite3
import tempfile
import unittest

from experience import World
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.presentation import copy
from taiko_bot.makina.qq import Command, parse
from taiko_bot.makina.service import _prepare

RETIRED = ('详情 16', '详情 #16', '详情', '接受 16', '放弃 16', '替换 16', '同谱目标 16', '同谱目标 16 2',
           '选择练习', '选择练习 2', '长期关注', '长期关注 3', '长期关注 第2页')
TABLES = ('practice_target', 'practice_target_exposure', 'continuous_target_action', 'practice_event', 'reward',
          'weekly_reward_opportunity')
LIST = '持续练习 · 当前推荐'


class PracticeListOnly(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.world = World(folder.name)
        self.reply('makina')

    def reply(self, command):
        world = self.world
        with world.fx.reader.grant(world.fx.actor) as grant:
            return _prepare(world.engine, grant, parse(command), world.now).reply

    def ledger(self):
        with sqlite3.connect(self.world.path) as db:
            return {table: db.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall() for table in TABLES}

    def pages(self, command):
        index = 1
        while True:
            reply = self.reply(f'{command} {index}')
            yield reply
            if not any(label == '下一页' for label, _ in reply.controls):
                return
            index += 1

    def title(self, chart):
        with self.world.fx.reader.grant(self.world.fx.actor) as grant:
            return copy.chart_line(load_catalog(grant._songs)[chart])

    def test_retired_commands_parse_to_the_list_and_never_to_usage(self):
        for prefix in ('makina', '真希奈'):
            for tail in RETIRED:
                self.assertEqual(parse(f'{prefix} {tail}'), Command('任务'), tail)
        # Only the retired words themselves are caught; anything else is still unknown.
        self.assertEqual(parse('makina 接受不了').page_name, '用法')
        self.assertEqual(parse('makina 详情 1 2 3').page_name, '用法')
        for word in ('详情', '编号', '固定', '长期关注', '同谱目标'):
            self.assertNotIn(word, copy.HELP)

    def test_old_buttons_and_typed_commands_open_the_list_and_change_no_data(self):
        current = self.reply('makina 任务')
        self.assertEqual(current.card.title, LIST)
        with sqlite3.connect(self.world.path) as db:
            number = db.execute('SELECT id FROM practice_target ORDER BY id LIMIT 1').fetchone()[0]
        before = self.ledger()
        self.assertTrue(before['practice_target'])
        for tail in (*RETIRED, f'详情 {number}', f'接受 {number}', f'放弃 {number}', f'替换 {number}',
                     f'同谱目标 {number}'):
            reply = self.reply(f'makina {tail}')
            self.assertEqual((reply.text, reply.controls), (current.text, current.controls), tail)
            self.assertNotIn('一起练习', reply.text)
            self.assertEqual(self.ledger(), before, tail)

    def test_list_text_picture_copy_and_buttons_carry_no_practice_number(self):
        world = self.world
        world.play()
        world.now += 100
        world.publish(world.now - 5)
        world.fx.offer(World.pool(spare=True)[9:])
        world.deliver()
        seen = 0
        for command in ('makina 任务', 'makina 历史练习'):
            for reply in self.pages(command):
                seen += len(reply.card.panels)
                for text in (reply.text, reply.card.transcript(), reply.caption):
                    self.assertNotRegex(text, '练习 #?[0-9]')
                    for word in ('详情', '同谱目标', '长期关注', '固定', '放弃', '替换'):
                        self.assertNotIn(word, text)
                for label, action in reply.controls:
                    self.assertNotRegex(label, '[0-9]')
                    self.assertRegex(action, '^makina(?: (?:任务|历史练习|本周练习记录)(?: [0-9]+)?)?$')
        self.assertGreater(seen, 6)

    def test_goal_pinned_earlier_is_still_checked_rewarded_and_listed_in_history(self):
        world = self.world
        with sqlite3.connect(world.path) as db:
            number, spec = db.execute("SELECT id,spec FROM practice_target WHERE "
                                      "json_extract(spec,'$.category')='score_growth' ORDER BY id LIMIT 1").fetchone()
            # Pinning is no longer offered; this is a row a player pinned while it was.
            db.execute("UPDATE practice_target SET status='accepted' WHERE id=?", (number,))
        chart = json.loads(spec)['chart']
        title = self.title(chart)
        self.assertTrue(any(title == panel.title for reply in self.pages('makina 任务') for panel in reply.card.panels))
        # A new sheet without that chart: the pinned goal leaves the current list.
        world.now += 100
        world.publish(world.now - 5)
        world.fx.offer(World.pool(spare=True)[9:])
        world.deliver()
        self.assertFalse(any(title == panel.title for reply in self.pages('makina 任务') for panel in reply.card.panels))
        listed = [panel for reply in self.pages('makina 历史练习') for panel in reply.card.panels if panel.title == title]
        self.assertEqual(len(listed), 1)
        self.assertNotIn(copy.STATUS['accepted'], listed[0].body)
        self.assertIn('成绩提升 · 待游玩', listed[0].body)
        with sqlite3.connect(world.path) as db:
            self.assertEqual(db.execute('SELECT status FROM practice_target WHERE id=?', (number,)).fetchone(),
                             ('accepted',))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reward').fetchone(), (0,))
        world.play()
        self.reply('makina 结算')
        with sqlite3.connect(world.path) as db:
            self.assertEqual(db.execute('SELECT status FROM practice_target WHERE id=?', (number,)).fetchone(),
                             ('completed',))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM practice_event WHERE target_id=? AND kind='goal'",
                                        (number,)).fetchone(), (1,))
            self.assertGreater(db.execute('SELECT COUNT(*) FROM reward').fetchone()[0], 0)
        listed = [panel for reply in self.pages('makina 历史练习') for panel in reply.card.panels if panel.title == title]
        self.assertEqual(len(listed), 1)
        self.assertIn('已达成目标', listed[0].body)
