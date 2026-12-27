"""A later correction can retire an item already added from a weekly letter."""
import json
import unittest

import test_r2c_self_recovery as recovery
import test_r2c_practice as practice
from scripts.makina.visit_metrics import Window
from scripts.makina.visit_metrics_qa import read_qa
from taiko_bot.makina import correspondence, practice_choices, service, shared_experience, visits
from taiko_bot.makina.qq import parse
from taiko_bot.makina.release_calendar import ANCHOR, WEEK

START = ANCHOR + 3 * WEEK
CHART = 'song:1:course:4'


class Recovery(unittest.TestCase):
    def restored(self, source):
        story = recovery.SelfRecovery()
        self.addCleanup(story.doCleanups)
        c = story.opened(source, 10)
        w = c.w
        story.play(c, 960000)
        story.play(c, 910000, WEEK)
        with story.hide(w):
            c.ask()
            c.sync(seconds=WEEK)
            c.ask()
            story.play(c, 1000000, exact=False, full_combo_cnt=1, dondaful_combo_cnt=1, crown='dondaful')
            c.ask()
            w.now = START + 100
            c.ask('makina 回信')
            original = json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind='week'"))['next']
            self.assertEqual([(i['play'], i['chart']) for i in original], [(1, CHART)])
            w.now += 20
            self.assertIn('加好了，已放进下次清单', c.ask('makina 加入清单 自主 1'))
            self.assertEqual(self.metrics(w)['hits'], 1)
        w.now = START + 6 * WEEK
        c.sync()
        c.ask()
        c.ask('makina 回信 1')
        self.assertIn('暂不可用', c.ask('makina 清单'))
        return c, w, original

    @staticmethod
    def metrics(w):
        return read_qa(w.fx.root, Window(START, ANCHOR, START + 3 * WEEK))['letter_to_list']

    def test_self_entry_can_be_renewed_from_current_evidence_without_reordering_or_paying_again(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w, old = self.restored(source)
                new = c.scalar("SELECT MAX(id) FROM practice_event WHERE kind='play'")
                self.assertGreater(new, 1)
                position = c.scalar('SELECT position FROM practice_checklist')
                frozen = ('practice_event', 'practice_target', 'weekly_reward_opportunity', 'reward', 'profile')
                before = {t: c.sql('SELECT * FROM ' + t) for t in frozen}
                page = c.ask('makina 自主练习')
                self.assertNotIn('都在清单里', page)
                self.assertNotIn('已在清单里', page)
                with w.fx.reader.grant(w.fx.actor) as g, w.engine.ledger.snapshot() as tx:
                    fresh = dict(old[0], play=new)
                    states = correspondence._open_targets(tx, g, [old[0], fresh], g.display_charts, w.now)
                    self.assertEqual(states, {'p1': 'gone', f'p{new}': 'open'})
                    item = next(r for r in shared_experience.recent(tx, g, w.now) if r.play_id == new)
                    self.assertEqual(practice_choices.shortcut(tx, g, item, w.now), new)
                self.assertIn('没有找到这一项', c.ask('makina 加入清单 自主 1'))
                page = c.ask(f'makina 加入清单 自主 {new}')
                self.assertIn('第1首', page)
                self.assertIn('加入清单后还没有新成绩', page)
                self.assertNotIn('暂不可用', page)
                self.assertEqual(c.sql('SELECT position,target_id,role FROM practice_checklist'),
                                 [(position, None, 'free')])
                self.assertEqual(c.scalar('SELECT origin FROM practice_checklist').partition('@')[0], f'self/{new}')
                self.assertEqual(c.scalar("SELECT subject FROM makina_visit WHERE page='清单' ORDER BY id DESC LIMIT 1"),
                                 f'add/p{new}')
                self.assertIn('已经在清单里', c.ask(f'makina 加入清单 自主 {new}'))
                self.assertIn('都在清单里', c.ask('makina 自主练习'))
                self.assertEqual({t: c.sql('SELECT * FROM ' + t) for t in frozen}, before)

    def test_revision_cannot_rewrite_the_original_letter_funnel(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w, old = self.restored(source)
                first, = c.sql("SELECT revision,payload FROM makina_review WHERE kind='week' AND start_at=?",
                               START - WEEK)
                self.assertGreaterEqual(first[0], 2)
                self.assertNotEqual(json.loads(first[1])['next'], old)
                self.assertEqual(self.metrics(w), dict(hits=1, eligible=1, pending=0, rate=1.0))

    def test_reselect_uses_the_existing_slot_in_a_full_list(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w, _ = self.restored(source)
                restored = c.scalar("SELECT MAX(id) FROM practice_event WHERE chart=? AND kind='play'", CHART)
                c.sync(*range(2, 10))
                c.ask()
                fresh = c.sql("SELECT id FROM practice_event WHERE chart<>? AND kind='play' ORDER BY id", CHART)
                self.assertEqual(len(fresh), 8)
                for number, in fresh[:-1]:
                    self.assertIn('加好了', c.ask(f'makina 加入清单 自主 {number}'))
                self.assertIn('清单已经有 8 项', c.ask(f'makina 加入清单 自主 {fresh[-1][0]}'))
                snapshot = 'SELECT chart,position,target_id FROM practice_checklist ORDER BY position'
                before = c.sql(snapshot)
                self.assertEqual(len(before), 8)
                with w.fx.reader.grant(w.fx.actor) as g, w.engine.ledger.snapshot() as tx:
                    item = next(r for r in shared_experience.recent(tx, g, w.now, limit=24) if r.play_id == restored)
                    self.assertEqual(practice_choices.shortcut(tx, g, item, w.now), restored)
                self.assertIn('重新选好了', c.ask(f'makina 加入清单 自主 {restored}'))
                self.assertEqual(c.sql(snapshot), before)

    def test_open_letter_between_list_edit_and_ack_cannot_cause_that_edit(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=1)
        c.ask()
        c.sync(1)
        c.ask()
        w.now = ANCHOR + WEEK + 110
        with w.fx.reader.grant(w.fx.actor) as g:
            add = service._prepare(w.engine, g, parse('makina 加入清单 自主 1'), w.now)
            self.assertEqual(add.receipt.subject, 'add/p1')
            letter = service._prepare(w.engine, g, parse('makina 回信'), w.now + 2)
            self.assertTrue(visits.acknowledge(w.engine.ledger, g, letter.receipt, 'open', w.now + 2))
            self.assertTrue(visits.acknowledge(w.engine.ledger, g, add.receipt, 'add', w.now + 5))
        result = read_qa(w.fx.root, Window(ANCHOR + WEEK, ANCHOR, ANCHOR + 5 * WEEK))
        self.assertEqual(result['letter_to_list'], dict(hits=0, eligible=1, pending=0, rate=0.0))
