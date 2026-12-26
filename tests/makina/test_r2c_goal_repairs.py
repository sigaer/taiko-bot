"""Real interrupted Publication chains and the one immutable goal ledger."""
import json
import unittest

from experience import iso
from test_r2b_goals import crown, specialist
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina import chapter_evidence, correspondence, goal_rewards, practice_revision
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


CHART = 'song:1:course:4'


class GoalRepairs(unittest.TestCase):
    def enrolled(self, *cards, rows=3):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=rows)
        c.ask()
        w.fx.offer(list(cards))
        w.deliver()
        c.ask()
        c.sync()
        c.ask()
        return c, w

    def paid(self, c):
        return c.sql("""SELECT (week-?)/?,exp,sand,json_extract(reference,'$.grade') FROM reward
                    WHERE kind='GoalReward' AND json_extract(reference,'$.chart')=? ORDER BY id""",
                     ANCHOR, WEEK, CHART)

    def progress(self, c, week):
        with c.w.engine.ledger.snapshot() as conn:
            return goal_rewards.progress(conn, c.w.fx.player, ANCHOR + week * WEEK)

    def stable(self, c):
        payments = c.sql('SELECT * FROM reward ORDER BY id')
        c.ask()
        c.sync()
        c.ask()
        self.assertEqual(payments, c.sql('SELECT * FROM reward ORDER BY id'))
        self.assertEqual(c.sql('SELECT exp,sand,bond FROM profile'),
                         c.sql('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward'))
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 0)
        return audit.ProgressAudit.assert_history(c)

    def corrected_score(self):
        c, w = self.enrolled(practice.action(1))
        c.sync(1, high_score=910000, best_score_rank=5, highscore_datetime=iso(w.now + 285))
        # The score only changed in a metadata update. The later play stalled.
        w.rows[0].update(high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
        c.sync()
        c.sync(1)
        c.sync()
        return c, w

    def test_corrected_score_retires_original_gold_until_a_real_upgrade(self):
        c, w = self.corrected_score()
        with interrupted_history(w):
            c.ask()
            self.assertEqual(self.paid(c), [(0, 10, 10, 'gold')])
        c.sync()
        c.ask()
        self.assertEqual(self.paid(c), [(0, 10, 10, 'gold')])
        self.assertFalse(self.progress(c, 0)['gold'])
        self.assertFalse(any(item.gold for item in c.experiences()))
        self.assertEqual([x.pb_after for x in c.experiences() if x.pb_delta], [910000])
        self.assertEqual(c.sql("""SELECT kind,json_extract(detail,'$.current_observation.record.high_score'),
                    json_extract(detail,'$.current_observation.record.best_score_rank') FROM practice_event e
                    WHERE kind IN ('growth-pb','growth-flag') AND """ + practice_revision.current() + ' ORDER BY kind'),
                         [('growth-flag', 910000, 5), ('growth-pb', 910000, 5)])
        memory = c.ask('makina 回忆 1')
        self.assertIn('成长回忆', memory)
        self.assertNotIn('第一枚金合格', memory)
        self.assertEqual(c.sql("SELECT kind FROM growth_memory WHERE kind='gold'"), [])
        card = json.loads(c.scalar('SELECT detail FROM personal_memory WHERE number=1'))
        self.assertTrue({'gold', 'first_gold'}.isdisjoint(card['tags']))
        self.assertEqual(audit.ProgressAudit.assert_history(c)['gold_pass'], 0)
        c.sync(1, seconds=WEEK, high_score=980000, best_score_rank=7, highscore_datetime=iso(w.now + WEEK - 15))
        c.ask()
        self.assertEqual(self.progress(c, 1)['gold'], {CHART})
        self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='gold'"), [(w.now - 15,)])
        self.assertEqual(self.paid(c), [(0, 10, 10, 'gold')])
        self.assertEqual(self.stable(c)['gold_pass'], 1)

    def test_a_real_improvement_before_the_repair_is_not_hidden_by_provisional_gold(self):
        c, w = self.corrected_score()
        with interrupted_history(w):
            c.ask()
            self.assertEqual(self.paid(c), [(0, 10, 10, 'gold')])
            c.sync(1, seconds=WEEK, high_score=980000, best_score_rank=7, highscore_datetime=iso(w.now + WEEK - 15))
            improved = w.now - 15
            c.ask()
        c.sync()
        c.ask()
        self.assertEqual(self.paid(c), [(0, 10, 10, 'gold')])
        self.assertEqual([x.play_at for x in c.experiences() if x.gold], [improved])
        self.assertEqual(self.progress(c, 1)['gold'], {CHART})
        self.assertFalse(self.progress(c, 0)['gold'])
        self.assertEqual(self.stable(c)['gold_pass'], 1)

    def fc_interval(self, early_gold, *others, span=WEEK):
        c, w = self.enrolled(crown(1), *others)
        c.sync(1, high_score=960000 if early_gold else 910000, best_score_rank=7 if early_gold else 5,
               full_combo_cnt=1, crown='gold', highscore_datetime=iso(w.now + 285))
        # At the endpoint, FC is independently proved but the PB clock is contradictory.
        c.sync(1, seconds=span, highscore_datetime=iso(ANCHOR - 3600))
        c.sync()
        return c, w

    def perfect(self, c, seconds=WEEK):
        c.sync(1, seconds=seconds, high_score=1000000, best_score_rank=8, dondaful_combo_cnt=1,
               crown='dondaful', highscore_datetime=iso(c.w.now + seconds - 15))
        c.ask()
        return c.w.now - 15

    def assert_period(self, c, week, goals, golds):
        start, end = ANCHOR + week * WEEK, ANCHOR + (week + 1) * WEEK
        w = c.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            letter = correspondence._counts(*correspondence._collect(conn, w.fx.player, start, end))
            chapter = chapter_evidence.summarize(conn, grant, start, end, w.now)
            for data in (letter, chapter):
                self.assertEqual((data['goals'], data['golds']), (goals, golds))

    def test_located_fc_preserves_the_true_grade_and_only_one_gold(self):
        for early in (True, False):
            with self.subTest(early_gold=early):
                c, w = self.fc_interval(early)
                with interrupted_history(w):
                    c.ask()
                    self.assertEqual(self.paid(c), [])
                    late = self.perfect(c)
                    self.assertEqual(self.paid(c), [(2, 8, 8, 'gold')])
                c.sync()
                c.ask()
                self.assertEqual(self.paid(c), [(2, 8, 8, 'gold'), (0, 12, 12, 'pass')])
                self.assertEqual(self.progress(c, 0)['gold'], {CHART} if early else set())
                self.assertEqual(self.progress(c, 2)['gold'], set() if early else {CHART})
                self.assert_period(c, 0, 1, int(early))
                self.assert_period(c, 2, 0, int(not early))
                first = ANCHOR + 1185
                self.assertEqual([x.play_at for x in c.experiences() if x.gold], [first if early else late])
                self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='gold'"),
                                 [(first if early else late,)])
                self.assertEqual(self.stable(c)['gold_pass'], 1)
                card = json.loads(c.scalar('SELECT detail FROM personal_memory'))
                self.assertIn('first_gold', card['tags'])
                if early:
                    self.assertNotIn('gold_at', card)
                else:
                    self.assertEqual(card['gold_at'], late)

    def test_an_earlier_real_upgrade_can_replace_the_late_receipt(self):
        c, w = self.enrolled(crown(1))
        c.sync(1, high_score=910000, best_score_rank=5, full_combo_cnt=1, crown='gold',
               highscore_datetime=iso(w.now + 285))
        c.sync(1, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
        first_gold = w.now - 15
        c.sync(1, seconds=WEEK, highscore_datetime=iso(ANCHOR - 3600))
        c.sync()
        with interrupted_history(w):
            c.ask()
            self.perfect(c)
            self.assertEqual(self.paid(c), [(2, 8, 8, 'gold')])
        c.sync()
        c.ask()
        self.assertEqual(self.paid(c), [(2, 8, 8, 'gold'), (0, 12, 12, 'pass')])
        self.assert_period(c, 0, 1, 1)
        self.assert_period(c, 2, 0, 0)
        self.assertEqual([x.play_at for x in c.experiences() if x.gold], [first_gold])
        self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='gold'"), [(first_gold,)])
        self.assertEqual(self.stable(c)['gold_pass'], 1)

    def test_an_already_paid_ordinary_pass_receives_at_most_one_difference(self):
        for upgraded in (True, False):
            with self.subTest(paid_before_repair=upgraded):
                c, w = self.fc_interval(True, span=300)
                with interrupted_history(w):
                    c.ask()
                    self.assertEqual(self.paid(c), [(0, 12, 12, 'pass')])
                    if upgraded:
                        self.perfect(c)
                        self.assertEqual(self.paid(c), [(0, 12, 12, 'pass'), (1, 8, 8, 'gold')])
                c.sync()
                c.ask()
                self.assertEqual(self.paid(c), [(0, 12, 12, 'pass'), (int(upgraded), 8, 8, 'gold')])
                self.assert_period(c, 0, 1, 1)
                self.assertFalse(self.progress(c, 1)['gold'])
                self.assertEqual(self.stable(c)['gold_pass'], 1)

    def test_other_target_on_same_chart_cannot_block_an_unpaid_gold(self):
        c, w = self.enrolled(practice.action(1))
        w.fx.offer([crown(1)])
        w.deliver()
        c.ask()
        c.sync()
        c.ask()
        c.sync(1, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
        c.sync(1, seconds=WEEK, high_score=910000, best_score_rank=5, highscore_datetime=iso(w.now + WEEK - 15))
        c.sync()
        with interrupted_history(w):
            c.ask()
            c.sync(1, seconds=WEEK, high_score=1000000, best_score_rank=8, full_combo_cnt=1,
                   dondaful_combo_cnt=1, crown='dondaful', highscore_datetime=iso(w.now + WEEK - 15))
            c.ask()
            # A separate FC goal won the chart this week. The PB upgrade was unpaid.
            self.assertEqual(self.paid(c), [(2, 20, 20, 'gold')])
        c.sync()
        c.ask()
        self.assertEqual(self.paid(c), [(2, 20, 20, 'gold'), (0, 10, 10, 'gold')])
        self.assert_period(c, 0, 1, 1)
        self.assert_period(c, 2, 1, 1)
        self.assertEqual(self.stable(c)['gold_pass'], 2)

    def test_ghost_upgrade_cannot_issue_weekly_extras_or_revoke_paid_assets(self):
        query = """SELECT id,entitlement,exp,sand FROM reward WHERE entitlement IN
                   ('continuous/weekly/three_golds','continuous/weekly/three_levels') ORDER BY id"""
        for before in (True, False):
            with self.subTest(other_goals_before_repair=before):
                c, w = self.fc_interval(True, practice.action(2), specialist(3, '巩固'))

                def other_goals():
                    c.sync(2, 3, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
                    c.ask()

                with interrupted_history(w):
                    c.ask()
                    self.perfect(c)
                    if before:
                        other_goals()
                    original = c.sql(query)
                    self.assertEqual([r[2:] for r in original], [(10, 10), (15, 15)] if before else [])
                c.sync()
                c.ask()
                if not before:
                    other_goals()
                self.assertEqual(c.sql(query), original)
                progress = self.progress(c, 2)
                self.assertEqual(progress['gold'], {'song:2:course:4', 'song:3:course:4'})
                self.assertEqual(progress['levels'], {'growth', 'daily'})
                self.assertEqual(progress['reached'], {'first_play', 'two_weeks'})
                self.assert_period(c, 2, 2, 2)
                counts = self.stable(c)
                self.assertEqual((counts['three_level_week'], counts['gold_pass']), (0, 3))

    def test_a_payment_clipped_by_the_weekly_cap_stays_clipped(self):
        c, w = self.enrolled(crown(1), crown(2), crown(3), crown(4), practice.action(6), practice.action(7), rows=7)
        w.fx.offer([crown(5)])
        w.deliver()
        c.ask()
        c.sync()
        c.ask()
        c.sync(1, high_score=960000, best_score_rank=7, full_combo_cnt=1, crown='gold',
               highscore_datetime=iso(w.now + 285))
        c.sync(1, seconds=WEEK, highscore_datetime=iso(ANCHOR - 3600))
        c.sync()
        with interrupted_history(w):
            c.ask()
            c.sync(2, 3, 4, 5, seconds=WEEK, high_score=960000, best_score_rank=7, full_combo_cnt=1, crown='gold',
                   highscore_datetime=iso(w.now + WEEK - 15))
            c.ask()
            c.sync(6, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
            c.ask()
            c.sync(7, high_score=910000, best_score_rank=5, highscore_datetime=iso(w.now + 285))
            c.ask()
            self.assertEqual(c.scalar("SELECT SUM(exp) FROM reward WHERE kind='GoalReward'"), 96)
            self.perfect(c, seconds=300)
            self.assertEqual(self.paid(c), [(2, 4, 4, 'gold')])
        c.sync()
        c.ask()
        self.assertEqual(self.paid(c), [(2, 4, 4, 'gold'), (0, 12, 12, 'pass')])
        self.assertEqual(c.sql("SELECT week,SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward' "
                               "GROUP BY week ORDER BY week"), [(ANCHOR, 12, 12), (ANCHOR + 2 * WEEK, 100, 100)])
        self.assertEqual(self.stable(c)['gold_pass'], 6)
