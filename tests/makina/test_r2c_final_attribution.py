"""Independent chronology checks on native Publications and acknowledged recommendations."""
import json
import unittest

from experience import iso
from test_r2b_goals import crown, score, specialist
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina import goal_rewards, practice_revision
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


DAY = 86400


class AttributionCase(unittest.TestCase):
    """Exercise the command path, including the real receipt and reward transactions."""

    def world(self, *, rows=3, source='wahlap', now=ANCHOR + 600):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=rows, source=source, now=now)
        c.ask()
        return c, w

    def issue(self, w, *cards):
        w.fx.offer(list(cards))
        w.deliver()
        return w.now

    def awards(self, c):
        return c.sql("SELECT (week-?)/?,SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward' "
                     "GROUP BY week ORDER BY week", ANCHOR, WEEK)

    def stable(self, c):
        original = audit.ProgressAudit.assets(c)
        c.ask()
        c.sync()
        c.ask()
        self.assertEqual(audit.ProgressAudit.assets(c), original)
        self.assertEqual(c.sql("SELECT exp,sand,bond FROM profile"),
                         c.sql("SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward"))
        return audit.ProgressAudit.assert_history(c)

    @staticmethod
    def early_play(c, issued):
        c.sync(1, 2, high_score=915000, best_score_rank=5, full_combo_cnt=1, crown='gold',
               update_datetime=iso(issued - 60))

    @staticmethod
    def next_week_grade(c):
        c.sync(1, 2, high_score=960000, best_score_rank=7, seconds=WEEK,
               highscore_datetime=iso(c.w.now + WEEK - 15))
        c.ask()


class FinalAttribution(AttributionCase):
    def test_late_upload_of_pre_delivery_play(self):
        for settle in (False, True):
            for offset in (-60, 0):
                with self.subTest(settle=settle, offset=offset):
                    c, w = self.world()
                    w.now += 240
                    issue = self.issue(w, score(1), crown(2), score(3))
                    if settle:
                        c.ask()
                    c.sync(1, 2, 3, high_score=915000, best_score_rank=5, full_combo_cnt=1, crown='gold',
                           update_datetime=iso(issue + offset))
                    c.ask()
                    self.assertEqual(c.sql("SELECT COUNT(*),COUNT(slot),SUM(growth) FROM weekly_reward_opportunity"),
                                     [(3, 3, 25)])
                    self.assertEqual(c.sql("SELECT DISTINCT occurred_at, json_extract(spec,'$.origin') "
                                           "FROM practice_event WHERE kind='play'"), [(issue + offset, 'self')])
                    self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
                    self.assertFalse(c.sql("SELECT chart,kind,json_extract(detail,'$.attribution') "
                                           "FROM practice_event WHERE kind IN ('goal','gold')"))

    def test_stalled_replay_cannot_complete_a_target_met_before_delivery(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                c, w = self.world(rows=2)
                w.now += 240
                issue = self.issue(w, score(1), crown(2))
                if stream:
                    c.ask()
                self.early_play(c, issue)
                if stream:
                    c.ask()
                c.sync(1, 2)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 4)
                self.assertFalse(c.sql("SELECT chart,kind,json_extract(detail,'$.attribution') FROM practice_event "
                                       "WHERE kind IN ('goal','gold') AND json_extract(spec,'$.category')<>'replay'"))

    def test_pre_delivery_pass_cannot_earn_a_later_gold_difference(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                c, w = self.world(rows=2)
                w.now += 240
                issue = self.issue(w, score(1), crown(2))
                self.early_play(c, issue)
                if stream:
                    c.ask()
                c.sync(1, 2)
                c.ask()
                self.next_week_grade(c)
                self.assertEqual(c.count("kind='play'"), 6)
                self.assertEqual(c.count("kind='growth-pb'"), 4)
                self.assertFalse(self.awards(c))

    def test_two_clocks_across_delivery_do_not_disqualify_the_crown_or_promote_an_early_best(self):
        for delayed in (True, False):
            with self.subTest(delayed=delayed):
                c, w = self.world(rows=3)
                w.now += 240
                issued = self.issue(w, score(1), crown(2), specialist(3))
                if not delayed:
                    c.ask()
                c.sync(1, 2, 3, high_score=955000, best_score_rank=7, highscore_datetime=iso(issued - 1),
                       update_datetime=iso(issued + 1), full_combo_cnt=1, crown='gold')
                if not delayed:
                    c.ask()
                # A later upload omits the old best clock. That does not
                # prove a post-delivery transition on any of the three goals.
                c.sync(1, 2, 3, highscore_datetime=None)
                c.ask()
                self.assertEqual(self.awards(c), [(0, 18, 18)])
                self.assertEqual(c.count("kind='play'"), 6)
                self.assertEqual(c.count("kind='growth-pb'"), 3)
                self.assertFalse(c.count("kind='goal' AND json_extract(spec,'$.category')='score_growth'"))
                self.assertFalse(c.count("kind='gold'"))
                c.sync(1, 2, 3, high_score=965000, highscore_datetime=iso(w.now + WEEK - 15), seconds=WEEK)
                c.ask()
                self.assertEqual(self.awards(c), [(0, 18, 18), (1, 12, 12)])
                self.assertEqual(c.sql("SELECT chart FROM practice_event WHERE kind='gold' ORDER BY chart"),
                                 [('song:2:course:4',), ('song:3:course:4',)])
                counts = self.stable(c)
                self.assertEqual((counts['practice'], counts['gold_pass']), (9, 2))

    def test_same_upload_distinguishes_a_real_early_play_from_a_metadata_correction(self):
        for visited in (True, False):
            with self.subTest(visited=visited):
                c, w = self.world(rows=2)
                w.now += 240
                issue = self.issue(w, score(1), score(2))
                c.ask()
                # Both rows show the same new best. Only #1 shows a new
                # attempt before issuance. #2 retains its old last-play clock.
                w.rows[1].update(high_score=915000, best_score_rank=5)
                c.sync(1, high_score=915000, best_score_rank=5, update_datetime=iso(issue - 60))
                if visited:
                    c.ask()
                c.sync(1, 2, seconds=WEEK)
                c.ask()
                self.assertFalse(self.awards(c))
                self.assertEqual(c.count("kind='play'"), 3)
                self.assertEqual(c.count("kind='growth-pb'"), 1)
                c.sync(1, 2, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
                c.ask()
                self.assertEqual(c.sql("SELECT json_extract(reference,'$.chart'),week,exp,sand FROM reward "
                                       "WHERE kind='GoalReward'"), [('song:2:course:4', ANCHOR + WEEK, 4, 4)])
                self.assertEqual(self.stable(c)['gold_pass'], 1)


class RepeatedSheets(AttributionCase):
    def test_one_play_between_two_issues_can_only_meet_the_earlier_goal(self):
        for immediate in (True, False):
            with self.subTest(immediate=immediate):
                c, w = self.world(rows=1)
                early = self.issue(w, dict(score(1), actionId='before'))
                if immediate:
                    c.ask()
                c.sync()
                w.now += 240
                late = self.issue(w, dict(crown(1), actionId='after'))
                if immediate:
                    c.ask()
                at = late - 60
                c.sync(1, high_score=950000, best_score_rank=7, full_combo_cnt=1, crown='gold',
                       update_datetime=iso(at), highscore_datetime=iso(at))
                c.ask()
                self.assertEqual(self.awards(c), [(0, 10, 10)])
                self.assertEqual(c.sql("SELECT e.kind,t.started_at,e.occurred_at,"
                                       "json_extract(e.spec,'$.action.actionId') "
                                       "FROM practice_event e JOIN practice_target t ON t.id=e.target_id "
                                       "WHERE json_extract(e.spec,'$.category')<>'replay'"),
                                 [('goal', early, at, 'before')])
                self.assertEqual(c.sql("SELECT json_extract(spec,'$.action.actionId') FROM practice_event "
                                       "WHERE kind='play'"), [('before',)])
                self.assertEqual(c.count("kind='growth-crown'"), 1)
                self.assertEqual(self.stable(c)['gold_pass'], 1)

    def test_new_recommendation_cannot_relabel_earlier_play_when_original_is_retired(self):
        for delayed in (True, False):
            with self.subTest(delayed=delayed):
                c, w = self.world(rows=1)
                self.issue(w, score(1))
                c.ask()
                c.sync(1, high_score=950000, best_score_rank=6)
                c.ask()
                self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"), [(10,)])
                w.now += 240
                start = self.issue(w, dict(specialist(1), actionId='train'))
                if not delayed:
                    c.ask()
                c.sync(1, high_score=955000, update_datetime=iso(start - 60))
                c.ask()
                self.assertEqual(c.count("kind='play'"), 2)
                self.assertEqual(c.count("kind='growth-pb'"), 2)
                self.assertEqual(c.sql("SELECT kind,json_extract(spec,'$.origin'),"
                                       "json_extract(spec,'$.action.actionId') "
                                       "FROM practice_event WHERE occurred_at=? ORDER BY kind", start - 60),
                                 [('growth-pb', 'self', None), ('play', 'self', None)])

    def test_completed_card_keeps_its_gold_when_a_higher_line_is_acknowledged_late(self):
        for delayed in (True, False):
            with self.subTest(delayed=delayed):
                c, w = self.world(rows=1)
                self.issue(w, dict(score(1), actionId='initial'))
                c.sync(1, high_score=950000, best_score_rank=6)
                c.ask()
                paid = c.sql("SELECT * FROM reward ORDER BY id")
                self.assertEqual(self.awards(c), [(0, 10, 10)])
                w.now += 240
                issued = self.issue(w, dict(score(1, 980000), actionId='higher'))
                if not delayed:
                    c.ask()
                # The next report describes a play before the new line was sent.
                c.sync(1, high_score=955000, update_datetime=iso(issued - 60))
                if not delayed:
                    c.ask()
                c.sync(1, high_score=980000, best_score_rank=7, seconds=WEEK)
                c.sync(1, high_score=988000, seconds=WEEK)
                c.ask()
                self.assertEqual(c.sql("SELECT kind,json_extract(spec,'$.origin'),target_id FROM practice_event "
                                       "WHERE occurred_at=? ORDER BY kind", issued - 60),
                                 [('growth-pb', 'self', None), ('play', 'self', None)])
                self.assertEqual(c.sql("SELECT json_extract(spec,'$.action.actionId'),kind,reward_week "
                                       "FROM practice_event WHERE kind IN ('goal','gold') "
                                       "AND json_extract(spec,'$.category')='score_growth' ORDER BY reward_week"),
                                 [('initial', 'goal', ANCHOR), ('higher', 'goal', ANCHOR + WEEK),
                                  ('higher', 'gold', ANCHOR + 2 * WEEK)])
                self.assertTrue(set(paid) <= set(c.sql("SELECT * FROM reward ORDER BY id")))
                self.assertEqual(self.awards(c), [(0, 10, 10), (1, 6, 6), (2, 4, 4)])
                counts = self.stable(c)
                self.assertEqual((counts['practice'], counts['gold_pass']), (4, 2))

    def test_old_early_pass_does_not_invalidate_later_lines_on_the_same_chart(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                c, w = self.world(rows=1)
                w.now += 240
                first = self.issue(w, dict(score(1), actionId='old-line'))
                c.sync(1, high_score=915000, best_score_rank=5, update_datetime=iso(first - 60))
                if stream:
                    c.ask()
                self.issue(w, dict(score(1, 950000), actionId='new-line'))
                c.sync(1, high_score=952000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
                if stream:
                    c.ask()
                self.issue(w, dict(crown(1), actionId='new-fc'))
                c.sync(1, high_score=973000, full_combo_cnt=1, crown='gold',
                       highscore_datetime=iso(w.now + WEEK - 15), seconds=WEEK)
                c.ask()
                self.assertEqual(c.sql("SELECT kind,json_extract(spec,'$.action.actionId'),reward_week "
                                       "FROM practice_event WHERE kind IN ('goal','gold') "
                                       "AND json_extract(spec,'$.category')<>'replay' ORDER BY reward_week,kind"),
                                 [('goal', 'new-line', ANCHOR), ('goal', 'new-fc', ANCHOR + WEEK),
                                  ('gold', 'new-line', ANCHOR + WEEK)])
                self.assertEqual(self.awards(c), [(0, 6, 6), (1, 20, 20)])
                self.assertEqual(c.count("kind='play' AND json_extract(spec,'$.origin')='self'"), 1)
                self.assertEqual(c.scalar("SELECT COUNT(slot) FROM weekly_reward_opportunity"), 2)
                counts = self.stable(c)
                self.assertEqual((counts['practice'], counts['gold_pass']), (3, 2))

    def test_three_sheets_same_day_same_chart_two_weeks_of_gold_upgrades(self):
        for consume in ('every', 'end_of_day', 'last'):
            with self.subTest(consume=consume):
                c, w = self.world(rows=1)

                def visit():
                    if consume == 'every':
                        c.ask()

                first = self.issue(w, dict(score(1), actionId='first-pb'))
                visit()
                c.sync(1, high_score=910000, best_score_rank=5)
                visit()
                second = self.issue(w, dict(crown(1), actionId='fc'))
                visit()
                c.sync(1, high_score=915000, full_combo_cnt=1, crown='gold')
                visit()
                third = self.issue(w, dict(score(1, 950000), actionId='second-pb'))
                visit()
                c.sync(1, high_score=940000, best_score_rank=6)
                if consume != 'last':
                    c.ask()
                    self.assertEqual(self.awards(c), [(0, 12, 12)])
                c.sync(1, high_score=950000, best_score_rank=7, seconds=WEEK)
                visit()
                c.sync(1, high_score=970000, seconds=WEEK)
                c.ask()
                self.assertEqual(c.scalar("SELECT COUNT(*) FROM practice_delivery_sync"), 3)
                self.assertEqual(c.sql("SELECT json_extract(e.spec,'$.action.actionId'),t.started_at,e.occurred_at,"
                                       "e.kind,(e.reward_week-?)/? FROM practice_event e JOIN practice_target t "
                                       "ON t.id=e.target_id WHERE json_extract(e.spec,'$.category')<>'replay' "
                                       "ORDER BY e.occurred_at,e.kind", ANCHOR, WEEK),
                                 [('first-pb', first, first + 285, 'goal', 0),
                                  ('fc', second, second + 285, 'goal', 0),
                                  ('first-pb', first, third + 285, 'gold', 0),
                                  ('second-pb', third, third + 285 + WEEK, 'goal', 1),
                                  ('fc', second, third + 285 + WEEK, 'gold', 1),
                                  ('second-pb', third, third + 285 + 2 * WEEK, 'gold', 2)])
                self.assertEqual(self.awards(c), [(0, 12, 12), (1, 8, 8), (2, 4, 4)])
                self.assertEqual(c.sql("SELECT (week-?)/?,COUNT(slot),SUM(growth) FROM weekly_reward_opportunity "
                                       "GROUP BY week ORDER BY week", ANCHOR, WEEK), [(n, 1, 8) for n in range(3)])
                counts = self.stable(c)
                self.assertEqual((counts['practice'], counts['gold_pass']), (5, 3))


class WeekAttribution(AttributionCase):
    def test_old_settled_week_is_unchanged_when_both_sources_begin_free_practice(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                old = ANCHOR - 2 * WEEK
                c, w = self.world(source=source, rows=14, now=old + 600)
                self.issue(w, score(1))
                c.ask()
                c.sync()
                c.sync(1, high_score=910000, best_score_rank=5)
                c.ask()
                w.now += WEEK + 2 * DAY
                c.ask()
                query = "SELECT * FROM reward WHERE week<? ORDER BY id"
                old_rewards = c.sql(query, ANCHOR)
                self.assertIsNone(goal_rewards.table(old))
                self.assertEqual(c.sql("SELECT reward_week,json_extract(spec,'$.category') FROM practice_event "
                                       "WHERE kind='goal' ORDER BY 2"), [(old, 'replay'), (old, 'score_growth')])
                self.assertEqual(self.awards(c), [])
                c.sync(*range(2, 15), seconds=ANCHOR - w.now - 300)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 1)
                c.sync(seconds=900)
                c.ask()
                c.sync(*range(2, 14))
                c.ask()
                c.sync(14, high_score=910000, best_score_rank=5, full_combo_cnt=1, crown='gold')
                c.ask()
                self.assertEqual(c.count("json_extract(spec,'$.origin')='self' AND target_id IS NULL"), 16)
                self.assertEqual(c.sql("SELECT COUNT(*),COUNT(slot),SUM(growth) FROM weekly_reward_opportunity "
                                       "WHERE week=?", ANCHOR), [(13, 12, 100)])
                w.now += WEEK + 2 * DAY
                c.ask()
                self.assertEqual(c.sql("SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward WHERE week=?", ANCHOR),
                                 [(105, 85, 4)])
                self.assertIsNone(goal_rewards.table(old))
                self.assertEqual(c.sql("SELECT reward_week,json_extract(spec,'$.category') FROM practice_event "
                                       "WHERE kind='goal' ORDER BY 2"), [(old, 'replay'), (old, 'score_growth')])
                self.assertEqual(self.awards(c), [])
                self.assertEqual(c.sql(query, ANCHOR), old_rewards)
                self.assertEqual(self.stable(c)['practice'], 14)

    def test_paid_december_21_goal_remains_once_after_the_first_independent_week(self):
        # The week immediately before R2 only completes its grace period on
        # Dec 29. It carries the 21 Dec prices, unlike the already closed W51.
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w = self.world(source=source, now=ANCHOR - WEEK + 600)
                self.issue(w, score(1))
                c.ask()
                c.sync()
                c.sync(1, high_score=910000, best_score_rank=5)
                c.ask()
                self.assertEqual(self.awards(c), [(-1, 6, 6)])
                w.now = ANCHOR + 2 * DAY
                c.sync()
                c.ask()
                old = c.sql('SELECT * FROM reward WHERE week<? ORDER BY id', ANCHOR)
                c.sync(2, high_score=910000, best_score_rank=5)
                c.ask()
                w.now += WEEK
                c.ask()
                self.assertEqual(self.awards(c), [(-1, 6, 6)])
                self.assertEqual(c.sql('SELECT * FROM reward WHERE week<? ORDER BY id', ANCHOR), old)
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward WHERE week=?', ANCHOR),
                                 [(10, 10, 1)])
                self.assertEqual(self.stable(c)['practice'], 2)

    def test_unplaced_self_practice_neither_uses_a_slot_nor_prevents_a_later_placed_play(self):
        edge = ANCHOR + WEEK
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w = self.world(rows=15, source=source, now=edge - 7200)
                self.assertFalse(c.count())
                self.assertFalse(c.sql("SELECT * FROM reward"))
                c.sync(*range(1, 13), seconds=3600)
                c.sync(13, high_score=865000, best_score_rank=5, full_combo_cnt=1, crown='gold',
                       update_datetime=None, seconds=4200)
                c.ask()
                self.assertEqual(c.count("chart='song:13:course:4' AND occurred_at IS NULL "
                                         "AND reward_week IS NULL"), 4)
                self.assertEqual(c.sql("SELECT DISTINCT week FROM reward"), [(ANCHOR,)])
                self.assertEqual(c.sql("SELECT COUNT(*),COUNT(slot),SUM(growth) FROM weekly_reward_opportunity"),
                                 [(12, 12, 100)])
                c.sync(13, 14)
                c.ask()
                if source == 'wahlap':
                    # A late single play can prove its own week. It belongs
                    # to the already-full first week, never to the upload week.
                    c.sync(15, high_score=930000, best_score_rank=5, full_combo_cnt=1, crown='gold',
                           highscore_datetime=iso(edge - 600), update_datetime=iso(edge - 600))
                    c.ask()
                    self.assertEqual(c.sql("SELECT week,slot,growth FROM weekly_reward_opportunity "
                                           "WHERE chart='song:15:course:4'"), [(ANCHOR, None, 0)])
                w.now += WEEK + 2 * DAY
                c.ask()
                self.assertEqual(c.sql("SELECT week,COUNT(slot),SUM(growth) FROM weekly_reward_opportunity "
                                       "GROUP BY week ORDER BY week"), [(ANCHOR, 12, 100), (edge, 2, 16)])
                first_bond = 4 if source == 'wahlap' else 3
                self.assertEqual(c.sql("SELECT week,SUM(exp),SUM(sand),SUM(bond) FROM reward "
                                       "GROUP BY week ORDER BY week"),
                                 [(ANCHOR, 105, 85, first_bond), (edge, 10, 10, 1)])
                self.assertFalse(c.count("json_extract(spec,'$.origin') IS NOT 'self' OR target_id IS NOT NULL"))
                self.assertFalse(c.sql("SELECT id FROM practice_target"))
                self.assertFalse(self.awards(c))
                counts = self.stable(c)
                self.assertEqual(counts['practice'], 16 if source == 'wahlap' else 15)

    def test_overflow_practice_then_recommendation_and_split_monday_clocks(self):
        c, w = self.world(rows=15)
        c.sync(*range(1, 13))
        c.ask()
        base = c.sql("SELECT id,week,kind,raw,exp,sand FROM reward ORDER BY id")
        self.assertEqual(c.sql("SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward "
                               "WHERE kind IN ('PracticeReward','WeeklyTier')"), [(100, 100, 80)])
        c.sync(13, high_score=865000, full_combo_cnt=1, crown='gold')
        c.ask()
        self.assertEqual(c.sql("SELECT id,week,kind,raw,exp,sand FROM reward ORDER BY id"), base)
        self.assertEqual(c.sql("SELECT kind,json_extract(spec,'$.origin'),target_id FROM practice_event "
                               "WHERE chart='song:13:course:4' ORDER BY kind"),
                         [(kind, 'self', None) for kind in ('growth-crown', 'growth-pb', 'play')])
        self.issue(w, score(13), crown(14))
        c.sync(13, high_score=910000, best_score_rank=5)
        c.ask()
        self.assertEqual(self.awards(c), [(0, 6, 6)])
        edge = ANCHOR + WEEK
        # A one-play crown can be dated at Monday +1s. The PB and its gold
        # badge cannot use either side of this two-second disagreement.
        c.sync(14, 15, seconds=edge + 16 - w.now, high_score=960000, best_score_rank=7,
               highscore_datetime=iso(edge - 1), full_combo_cnt=1, crown='gold')
        c.ask()
        self.assertEqual(self.awards(c), [(0, 6, 6), (1, 12, 12)])
        self.assertEqual(c.sql("SELECT occurred_at,interval_start,interval_end,reward_week FROM practice_event "
                               "WHERE chart IN ('song:14:course:4','song:15:course:4') "
                               "AND kind IN ('growth-pb','growth-flag')"),
                         [(None, edge - 1, edge + 1, None)] * 4)
        self.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event WHERE "
                               "chart IN ('song:14:course:4','song:15:course:4') "
                               "AND kind IN ('play','growth-crown')"),
                         [(edge + 1, edge)] * 4)
        self.assertEqual(c.count("chart='song:15:course:4' AND json_extract(spec,'$.origin')='self'"), 4)
        self.assertFalse(c.count("chart='song:15:course:4' AND target_id IS NOT NULL"))
        c.sync(13, high_score=950000, best_score_rank=6)
        c.ask()
        self.assertEqual(self.awards(c), [(0, 6, 6), (1, 16, 16)])
        self.assertEqual(c.sql("SELECT week,COUNT(*),COUNT(slot),SUM(growth) FROM weekly_reward_opportunity "
                               "GROUP BY week ORDER BY week"), [(ANCHOR, 13, 12, 100), (edge, 3, 3, 25)])
        self.assertEqual(c.sql("SELECT slot,growth FROM weekly_reward_opportunity "
                               "WHERE week=? AND chart='song:13:course:4'", ANCHOR), [(None, 0)])
        w.now += WEEK + 2 * DAY
        c.ask()
        self.assertEqual(c.sql("SELECT week,SUM(exp),SUM(sand),SUM(bond) FROM reward GROUP BY week ORDER BY week"),
                         [(ANCHOR, 111, 91, 4), (edge, 36, 36, 3)])
        counts = self.stable(c)
        self.assertEqual((counts['practice'], counts['gold_pass']), (17, 2))


class InterruptedAttribution(AttributionCase):
    def test_recovered_pre_delivery_play_disproves_a_provisional_pass(self):
        for checkpoint in (False, True):
            with self.subTest(checkpoint=checkpoint):
                c, w = self.world(rows=2)
                w.now += 240
                issue = self.issue(w, score(1), crown(2))
                c.ask()
                if checkpoint:
                    c.sync()
                    c.ask()
                self.early_play(c, issue)
                c.sync(1, 2)
                with interrupted_history(w):
                    c.ask()
                    paid = c.sql("SELECT * FROM reward ORDER BY id")
                    before = self.awards(c)
                c.sync()
                c.ask()
                self.assertEqual(c.scalar("SELECT COUNT(*) FROM practice_evidence_gap"), 0)
                self.assertEqual(c.count("kind='play'"), 4)
                self.assertTrue(set(paid) <= set(c.sql("SELECT * FROM reward ORDER BY id")))
                self.assertEqual(self.awards(c), before)
                self.next_week_grade(c)
                self.assertEqual(c.count("kind='play'"), 6)
                self.assertEqual(self.awards(c), before)
                self.assertFalse(any(entry.goal or entry.gold for entry in c.experiences()))

    def test_disproved_pass_and_gold_keep_existing_assets_but_cannot_count_toward_three_golds(self):
        c, w = self.world(rows=4)
        w.now += 240
        issue = self.issue(w, score(1), crown(2), score(3), score(4))
        c.ask()
        self.early_play(c, issue)
        c.sync(1, 2)
        with interrupted_history(w):
            c.ask()
            self.next_week_grade(c)
            original = c.sql("SELECT * FROM reward ORDER BY id")
            unlocked = c.sql("SELECT achievement_id,unlocked_at FROM achievement_unlock")
            cards = c.sql("SELECT number,chart FROM personal_memory")
        c.sync()
        c.ask()
        self.assertFalse(c.sql("SELECT kind,chart FROM growth_memory "
                               "WHERE kind IN ('goal','stretch','gold','gold10')"))
        self.assertTrue(set(cards) <= set(c.sql("SELECT number,chart FROM personal_memory")))
        for raw, in c.sql("SELECT detail FROM personal_memory"):
            card = json.loads(raw)
            self.assertFalse(card.get('target'))
            self.assertTrue({'goal', 'gold', 'first_goal', 'first_gold'}.isdisjoint(card['tags']))
        c.sync(3, 4, high_score=965000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
        c.ask()
        self.assertTrue(set(original) <= set(c.sql("SELECT * FROM reward ORDER BY id")))
        self.assertTrue(set(unlocked) <= set(c.sql("SELECT achievement_id,unlocked_at FROM achievement_unlock")))
        self.assertFalse(c.sql("SELECT exp FROM reward WHERE entitlement='continuous/weekly/three_golds'"))
        self.assertEqual(c.sql("SELECT chart FROM practice_event e WHERE kind IN ('goal','gold') "
                               "AND json_extract(spec,'$.category')<>'replay' AND " + practice_revision.current() +
                               " ORDER BY chart"), [('song:3:course:4',), ('song:4:course:4',)])
        with w.engine.ledger.snapshot() as conn:
            progress = goal_rewards.progress(conn, w.fx.player, ANCHOR + WEEK)
            self.assertEqual(progress['gold'], {'song:3:course:4', 'song:4:course:4'})
        counts = self.stable(c)
        self.assertEqual((counts['practice'], counts['gold_pass']), (8, 2))

    def test_clock_only_change_cannot_make_one_attempt_into_two_across_monday(self):
        edge = ANCHOR + WEEK
        for hidden in (True, False):
            with self.subTest(hidden=hidden):
                c, w = self.world(rows=1, now=edge - 1000)
                w.now += 240
                issue = self.issue(w, score(1))
                c.ask()
                c.sync(1, high_score=915000, best_score_rank=5, update_datetime=iso(issue - 60))
                w.rows[0]['update_datetime'] = iso(edge + 60)
                c.sync(seconds=600)  # Still stage 9. Only the update clock changed.
                if hidden:
                    with interrupted_history(w):
                        c.ask()
                        original = c.sql("SELECT * FROM reward ORDER BY id")
                else:
                    original = []
                c.sync()
                c.ask()
                self.assertTrue(set(original) <= set(c.sql("SELECT * FROM reward ORDER BY id")))
                self.assertEqual(c.sql("SELECT COUNT(slot),SUM(growth) FROM weekly_reward_opportunity"), [(1, 8)])
                self.assertFalse(c.sql("SELECT exp FROM reward WHERE entitlement='continuous/weekly/two_weeks'"))
                self.assertFalse(any(entry.goal or entry.gold for entry in c.experiences()))
                counts = self.stable(c)
                self.assertEqual((counts['practice'], counts['score']), (1, 1))

    def test_other_binding_saw_the_real_play_before_the_issuer_encountered_a_gap(self):
        edge = ANCHOR + WEEK
        for changed_clock in (False, True):
            with self.subTest(changed_clock=changed_clock):
                c, w = self.world(rows=1, now=edge - 1000)
                issuer, other = w.fx.actor, 'qq_official:earlier_witness'
                w.fx.state.records.append((2, other, w.fx.player, 1, 1, w.fx.source, 0))
                w.fx.actor = other
                c.ask()
                w.fx.actor = issuer
                w.now += 240
                issued = self.issue(w, score(1))
                c.ask()
                at = issued - 60 if changed_clock else issued + 60
                c.sync(1, high_score=915000, best_score_rank=5, update_datetime=iso(at))
                w.fx.actor = other
                c.ask()
                self.assertEqual(c.count("kind='play' AND json_extract(spec,'$.origin')='self'"), 1)
                self.assertFalse(self.awards(c))
                w.fx.actor = issuer
                if changed_clock:
                    w.rows[0]['update_datetime'] = iso(edge + 60)
                c.sync(seconds=600)
                with interrupted_history(w):
                    c.ask()
                c.sync()
                for actor in (issuer, other, issuer):
                    w.fx.actor = actor
                    c.ask()
                with self.subTest(check='slots'):
                    self.assertEqual(c.sql("SELECT week,slot,growth FROM weekly_reward_opportunity"),
                                     [(ANCHOR, 1, 8)])
                with self.subTest(check='goal'):
                    self.assertEqual(self.awards(c), [] if changed_clock else [(0, 6, 6)])
                with self.subTest(check='attendance'):
                    self.assertEqual(c.count("kind='play'"), 1)
                    self.assertEqual(self.stable(c)['practice'], 1)
