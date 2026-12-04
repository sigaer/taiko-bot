"""Recommendation-started practices through the native reader and UI 2.0 layouts."""
from dataclasses import replace
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experience import World
from taiko_bot.makina.presentation import copy
from taiko_bot.makina.presentation.canvas import Canvas, Fonts
from taiko_bot.makina.presentation.image import available_font
from taiko_bot.makina.presentation import layouts
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reason_codes import ReasonCode
from taiko_bot.makina.service import _prepare, settle_for_sheet


class SheetUIIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.world = World(temp.name)
        self.font = available_font('/home/sigaer/taiko')

    def prepare(self, text):
        w = self.world
        with w.fx.reader.grant(w.fx.actor) as grant:
            return _prepare(w.engine, grant, parse(text), w.now).reply

    def detail(self, reply):
        canvas = Canvas(Fonts(self.font))
        with patch.object(layouts, '_steps', wraps=layouts._steps) as steps:
            layouts.detail(canvas, reply.screen)
        return '\n'.join(canvas.strings), steps.call_args.args[-1]

    def test_sheet_starts_without_accept_and_fixing_keeps_the_same_start(self):
        w = self.world
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
        with sqlite3.connect(w.path) as db:
            number, start, baseline = db.execute(
                "SELECT id,accepted_at,baseline FROM mission WHERE status='offered' ORDER BY id LIMIT 1").fetchone()
            self.assertIsNotNone(start)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM activity WHERE kind='MissionAccepted'").fetchone()[0], 0)
        reply = self.prepare(f'makina 详情 {number}')
        self.assertTrue(reply.screen.practices[0].started)
        self.assertIn('自动核验', reply.text)
        self.assertNotIn('接受练习', reply.text)
        self.assertFalse(any(command.startswith('makina 接受') for _, command in reply.controls))
        words, done = self.detail(reply)
        self.assertEqual(done, 1)
        self.assertIn('开始记录', words)
        self.assertIn('自动核验', words)
        self.assertNotIn('约好练习', words)
        self.assertNotIn('接受练习', words)

        w.now += 30
        self.prepare(f'makina 接受 {number}')
        fixed = self.prepare(f'makina 详情 {number}')
        self.assertIn('已固定', fixed.text)
        self.assertIn('换一批推荐也会保留', fixed.text)
        self.assertEqual(self.detail(fixed)[1], 1)
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute('SELECT accepted_at,baseline FROM mission WHERE id=?',
                                        (number,)).fetchone(), (start, baseline))

    def test_any_picture_page_settles_without_accept_and_repeated_views_do_not_pay_twice(self):
        self.prepare('makina')
        number = self.prepare('makina 任务').screen.practices[0].number
        w = self.world
        w.play()
        # Opening a page that used to be text now settles before UI 2.0 draws it.
        rewards = self.prepare('makina 奖励')
        self.assertIsNotNone(rewards.screen)
        self.assertGreater(rewards.screen.notice.completed, 0)
        completed = self.prepare(f'makina 详情 {number}')
        self.assertIn('已完成', completed.text)
        self.assertEqual(self.detail(completed)[1], 4)
        with sqlite3.connect(w.path) as db:
            paid = db.execute('SELECT COUNT(*) FROM reward').fetchone()[0]
        self.prepare('makina 成长')
        self.prepare('makina 奖励')
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reward').fetchone()[0], paid)

    def test_missing_start_is_not_drawn_as_started_or_hidden_by_text_fallback(self):
        from test_presentation import catalog, state
        from taiko_bot.makina.display_projection import project
        from taiko_bot.makina.presentation import render
        data = state()
        data['missions'][0]['accepted_at'] = None
        reply = render(project(parse('makina 详情 16'), data, catalog()))
        self.assertFalse(reply.screen.practices[0].started)
        words, done = self.detail(reply)
        self.assertEqual(done, 0)
        self.assertIn(copy.START_PENDING, reply.text)
        self.assertIn('起点还没能确认', words)
        self.assertNotIn('已经开始记录', words)
        # A source diagnostic must still take priority over the general hint.
        row = replace(reply.screen.practices[0], feedback=ReasonCode.SOURCE_INTERVAL_INVALID)
        self.assertEqual(copy.detail_line(row), copy.feedback(ReasonCode.SOURCE_INTERVAL_INVALID))
