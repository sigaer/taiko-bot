"""The ordinary pass owns the long challenge even when its score grade has another clock."""
import json
import unittest

from experience import iso
import test_r2c_evidence_audit as audit
from taiko_bot.makina import shared_experience, weekly_budget
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.makina.shared_experience_evidence import verify
from taiko_bot.makina.shared_experience_query import _FACTS


class LongClock(unittest.TestCase):
    prepare = audit.PersonalBestEvidence.prepare

    def test_weekly_bond_dates_the_first_session_and_never_uses_the_later_score_capture(self):
        week = ANCHOR + WEEK * 5
        for lower in (week + 7200, week - 7200):
            with self.subTest(lower=lower):
                c, w = self.prepare(card=audit.specialist(1))
                c.sync(seconds=lower - w.now)
                c.ask()
                c.sync(1, seconds=week + WEEK + 1200 - lower, high_score=930000, stage_cnt=10,
                       update_datetime=iso(week + WEEK - 7200))
                settlement = c.ask()
                self.assertIn('目标奖励各 +6', settlement)
                for page in (settlement, c.ask('makina 共同经历')):
                    self.assertIn('普通达成已计入奖励周，金合格周还不能确定', page)
                    self.assertNotIn('目标未归入特定奖励周', page)
                with w.engine.ledger.snapshot() as db:
                    row, = db.execute(_FACTS + "e.kind='goal' AND e.target_id IS NOT NULL "
                                       "AND json_extract(e.spec,'$.kind')='progress'", (w.fx.player,))
                    self.assertEqual(row['reward_week'], week)
                    detail = json.loads(row['detail'])
                    self.assertIsNone(detail['gold_clock']['reward_week'])
                    fact = verify(row)
                    self.assertTrue(fact.gold)
                    self.assertIsNone(fact.reward_week)
                    self.assertEqual(fact.pass_week, week if lower > week else None)
                    self.assertEqual(shared_experience.long_challenges(db, w.fx.player, week),
                                     (row['target_id'],) if lower > week else ())
                    facts = weekly_budget.bond_week(db, w.fx.player, week, load_rules())
                    self.assertEqual(facts.charts, 1)
                    self.assertLess(len(facts.directions), 3)
                    self.assertEqual(facts.long, lower > week)
                w.now = c.scalar('SELECT grace_end FROM cycle WHERE week=?', week)
                c.ask()
                c.ask()
                self.assertEqual(c.scalar('SELECT sum(bond) FROM reward WHERE week=?', week),
                                 2 if lower > week else 1)
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])
