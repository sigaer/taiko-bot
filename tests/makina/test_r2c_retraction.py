"""Paid history survives corrections. Only verified witnesses may unlock new benefits."""
import json
import unittest

from test_r2b_goals import score
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina import correspondence, goal_rewards, practice_choices, practice_revision
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class Retraction(unittest.TestCase):
    def signed(self, *, now=ANCHOR + 600):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2, now=now)
        c.ask()
        w.fx.offer([score(1)])
        w.deliver()
        c.ask()
        # Observe the unchanged count after delivery so a later four-play
        # interval can be placed entirely on this side of the original card.
        c.sync()
        c.ask()
        return c, w

    def facts(self, c):
        with c.w.engine.ledger.snapshot() as conn:
            return [(row['kind'], row['week'], row['gold']) for row in goal_rewards.facts(conn, c.w.fx.player)]

    def paid(self, c):
        return c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id")

    def test_an_earlier_verified_pass_cannot_pay_again_after_a_counter_reset(self):
        for endpoint in (915000, 955000):
            with self.subTest(endpoint=endpoint):
                c, w = self.signed()
                c.sync(1, stage_cnt=12, high_score=909000)
                c.sync(1, stage_cnt=9, high_score=endpoint, seconds=WEEK)
                with interrupted_history(w):
                    c.ask()
                    paid = self.paid(c)
                    amount = 10 if endpoint == 955000 else 6
                    self.assertEqual(paid, [(ANCHOR + WEEK, amount, amount)])
                c.ask()
                self.assertEqual(self.facts(c), [('goal', ANCHOR, False)])
                self.assertEqual(self.paid(c), paid)
                c.sync(1, stage_cnt=12)
                c.ask()
                self.assertEqual(self.facts(c), [('goal', ANCHOR, False)])
                c.sync(1, high_score=965000, seconds=WEEK)
                c.ask()
                self.assertEqual(self.facts(c), [('goal', ANCHOR, False), ('gold', ANCHOR + WEEK * 2, True)])
                extra = [] if amount == 10 else [(ANCHOR + 2 * WEEK, 4, 4)]
                self.assertEqual(self.paid(c), paid + extra)
                self.assertFalse(c.sql("SELECT id FROM reward WHERE entitlement='continuous/weekly/two_weeks'"))
                c.sync()
                c.ask()
                self.assertEqual(self.paid(c), paid + extra)
                self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 2)

    def test_withdrawn_week_loses_its_witnesses_even_when_the_letter_was_opened(self):
        c, w = self.signed()
        c.sync(1, stage_cnt=12, high_score=835000)
        c.sync(1, stage_cnt=9, high_score=955000, seconds=WEEK)
        with interrupted_history(w):
            c.ask()
            receipt = c.scalar("SELECT id FROM practice_event WHERE kind='play'")
            w.now += WEEK
            c.ask('makina 回信')
            week = ANCHOR + WEEK
            old = self.letter(c, week)
            self.assertIn(receipt, old['ids'])
            self.assertEqual(old['total']['golds'], 1)
            original = c.sql('SELECT * FROM reward ORDER BY id')
        c.ask()
        response = c.ask('makina 回信')
        self.assertIn('修订', response)
        self.assertNotIn('955,000', response)
        latest = self.letter(c, week)
        for key in ('ids', 'moments', 'played'):
            self.assertEqual(latest[key], [])
        self.assertEqual(latest['total']['charts'], 0)
        self.assertTrue(set(original) <= set(c.sql('SELECT * FROM reward')))
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
            self.assertEqual(practice_choices.verified(db, grant, w.now, [receipt]), {})
            self.assertFalse(correspondence._practised(db, grant.player_id, week, week + WEEK))
            self.assertFalse(goal_rewards.progress(db, grant.player_id, week)['played'])
        self.assertEqual(c.sql("SELECT reward_week FROM practice_event e WHERE kind='play' AND " +
                               practice_revision.current()), [(ANCHOR,)])
        c.ask('makina 回信')
        self.assertEqual(latest, self.letter(c, week))
        self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 1)

    def test_return_to_a_seen_count_cannot_hide_the_true_first_ninth_play(self):
        c, w = self.signed()
        c.sync(1, stage_cnt=9, high_score=832000)
        early = w.fx.publication['commitId']
        c.sync(1, stage_cnt=12, high_score=845000)
        high = w.fx.publication['commitId']
        c.sync(1, stage_cnt=9, high_score=920000, seconds=WEEK)
        with interrupted_history(w):
            c.ask()
            self.assertEqual(self.paid(c), [(ANCHOR + WEEK, 6, 6)])
        c.ask()
        c.sync()
        c.ask()
        self.assertEqual(self.facts(c), [])
        for kind in ('play', 'growth-pb'):
            actual = c.sql("SELECT publication,reward_week FROM practice_event e WHERE kind=? AND "
                           + practice_revision.current() + ' ORDER BY id', kind)
            self.assertEqual(actual, [(early, ANCHOR), (high, ANCHOR)])
        self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 2)

    @staticmethod
    def letter(c, week):
        return json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind='week' AND start_at=?", week))
