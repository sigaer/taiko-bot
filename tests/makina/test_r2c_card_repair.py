"""A better source interval must update the card behind a bookmark in place."""
import json
import re
import unittest

from experience import iso
import test_r2c_final_parity as parity
from test_r2c_practice import action
from taiko_bot.makina.release_calendar import WEEK


class KeptCard(unittest.TestCase):
    def received(self):
        c, w = parity.FinalParity.opened(self)
        w.fx.offer([action(1)])
        w.deliver()
        c.ask()
        return c, w

    def test_corrected_start_preserves_bookmark_and_replaces_only_the_unsupported_gain(self):
        for improved in (False, True):
            with self.subTest(improved=improved):
                c, w = self.received()
                w.rows[0]['high_score'] = 880000
                c.sync()
                if improved:
                    c.sync(1, high_score=960000, highscore_datetime=iso(w.now + 285))
                else:
                    c.sync(1)
                c.sync()
                bookmark = 'SELECT memory_key,number,recorded_at,favorite_at FROM personal_memory WHERE number=1'
                with parity.interrupted_history(w):
                    c.ask()
                    c.ask('makina 收藏回忆 1')
                    original, = c.sql(bookmark)
                    self.assertIsNotNone(original[-1])
                    self.assertEqual(json.loads(c.scalar('SELECT detail FROM personal_memory WHERE number=1'))['before'],
                                     820000)
                    paid = c.sql('SELECT id,exp,sand FROM reward ORDER BY id')
                    witness = c.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='score'")
                    self.assertEqual(len(witness), 1)
                c.sync()
                page = c.ask('makina 回忆卡 1')
                self.assertEqual(c.sql(bookmark), [original])
                self.assertEqual(c.sql('SELECT id,exp,sand FROM reward ORDER BY id'), paid)
                self.assertNotIn('140,000 分', page)
                self.assertIsNone(re.search(r'(?<!\d)60,000 分', page))
                detail = json.loads(c.scalar('SELECT detail FROM personal_memory WHERE number=1'))
                if improved:
                    self.assertEqual((detail['before'], detail['after'], detail['delta']), (880000, 960000, 80000))
                    self.assertIn('最佳成绩多了 80,000 分', page)
                    self.assertIn('pb', detail['tags'])
                else:
                    self.assertNotIn('pb', detail['tags'])
                    self.assertNotIn('delta', detail)
                    self.assertEqual(c.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='score-pending'"),
                                     witness)
                    self.assertEqual(c.count("kind='correction'"), 1)
                    self.assertIn('记下一次练习', page)
                    c.sync(1, high_score=960000, highscore_datetime=iso(w.now + 285))
                    c.ask()
                    self.assertEqual(c.sql("SELECT kind,occurred_at FROM growth_memory WHERE kind LIKE 'score%'"),
                                     [('score', w.now - 15)])
                self.assertEqual(c.sql(bookmark), [original])
                parity.audit.ProgressAudit.assert_history(c)

    def test_first_real_improvement_survives_a_later_stalled_play_with_the_same_score(self):
        for dated in (True, False):
            with self.subTest(dated=dated):
                c, w = self.received()
                clock = {'highscore_datetime': iso(w.now + 285)} if dated else {}
                c.sync(1, high_score=960000, best_score_rank=7, **clock)
                first = w.now - 15
                c.sync(1)
                c.sync()
                with parity.interrupted_history(w):
                    c.ask()
                c.sync()
                c.ask()
                self.assertEqual(c.count("kind='play'"), 2)
                self.assertEqual(c.count("kind='correction'"), 0)
                stories = c.experiences()
                self.assertEqual(len(stories), 2)
                self.assertEqual([(s.pb_before, s.pb_after, s.occurred_at) for s in stories if s.pb_delta],
                                 [(820000, 960000, first)])
                page = c.ask('makina 回忆卡 1')
                self.assertIn('最佳成绩多了 140,000 分', page)
                self.assertNotIn('修正后', page)
                self.assertEqual(parity.audit.ProgressAudit.assert_history(c)['score'], 1)

    def test_missing_archive_cannot_bypass_a_newer_observed_standing(self):
        c, w = self.received()
        w.rows[0]['high_score'] = 930000
        c.sync()
        c.ask()  # already above the line, with no play since issuance
        c.sync(1, seconds=WEEK)
        c.sync()
        with parity.interrupted_history(w):
            c.ask()
            self.assertEqual(c.count("kind='growth-pb'"), 0)
            self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"), [])
        c.sync()
        c.ask()
        self.assertEqual(c.count("kind='play'"), 1)
        self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(5, 5)])
        self.assertEqual(c.count("kind='correction'"), 0)
        parity.audit.ProgressAudit.assert_history(c)
