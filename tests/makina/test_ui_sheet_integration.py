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

    def test_sheet_starts_without_accept_and_the_old_accept_button_changes_nothing(self):
        w = self.world
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
        with sqlite3.connect(w.path) as db:
            number, start, baseline = db.execute('SELECT id,started_at,baseline FROM practice_target LIMIT 1').fetchone()
        self.assertIsNotNone(start)
        for command in (f'makina 详情 {number}', f'makina 接受 {number}'):
            self.assertEqual(self.prepare(command).card.title, '持续练习 · 当前推荐')
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute('SELECT status,started_at,baseline FROM practice_target WHERE id=?',
                                        (number,)).fetchone(), ('offered', start, baseline))

    def test_any_picture_page_settles_without_accept_and_repeated_views_do_not_pay_twice(self):
        self.prepare('makina')
        self.world.play()
        rewards = self.prepare('makina 奖励')
        self.assertIsNotNone(rewards.card)
        before = self.world.engine.rebuild(self.world.fx.player)
        self.assertGreater(before['exp'], 0)
        self.prepare('makina 奖励')
        self.assertEqual(self.world.engine.rebuild(self.world.fx.player), before)
