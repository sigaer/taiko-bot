"""A real return to a chart and an exploration receipt have different evidence."""
import json
import unittest

import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from test_r3_runtime import training
from taiko_bot.makina import weekly_budget
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class PracticeDirections(unittest.TestCase):
    def test_exploration_never_turns_a_debut_into_a_return(self):
        for new in (True, False):
            for delayed in (True, False):
                with self.subTest(new=new, delayed=delayed):
                    c = practice.Practice()
                    self.addCleanup(c.doCleanups)
                    w = c.setup_world(rows=3)
                    if new:
                        w.rows[0].update(stage_cnt=0, high_score=0, clear_cnt=0, crown='none', best_score_rank=0)
                        c.sync()
                    c.ask()
                    w.fx.offer([training(1, explore=new)])
                    w.deliver()
                    if not delayed:
                        c.ask()
                    c.sync(1, high_score=960000, clear_cnt=1, full_combo_cnt=1, crown='gold', best_score_rank=5)
                    c.ask()
                    counts = audit.ProgressAudit.assert_history(c)
                    self.assertEqual((counts['practice'], counts['replay'], counts['exploration']),
                                     (1, int(not new), int(new)))
                    self.assertEqual(counts['variety_week'], int(not new))
                    expected = {'score_growth', 'crown'} | ({'discovery'} if new else {'specialist', 'replay'})
                    with w.engine.ledger.snapshot() as tx:
                        rules = json.loads(tx.execute('SELECT rules FROM cycle WHERE week=?', (ANCHOR,)).fetchone()[0])
                        facts = weekly_budget.bond_week(tx, w.fx.player, ANCHOR, rules)
                        self.assertEqual((facts.charts, facts.directions, facts.credited), (1, expected, expected))
                    if new:
                        self.assertNotIn('replay', json.loads(c.scalar('SELECT behaviors FROM weekly_reward_opportunity')))
                        self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
                    w.now += WEEK + 2 * 86400
                    c.ask()
                    self.assertEqual(c.scalar('SELECT SUM(bond) FROM reward'), 2 if new else 3)
                    c.sync(1)
                    c.ask()
                    self.assertEqual(audit.ProgressAudit.assert_history(c)['replay'], 1)
                    self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)
