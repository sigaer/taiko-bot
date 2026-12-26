"""Real native rows on each supported course, independent of recommendation coverage."""
import json
import unittest

import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from test_native import overseas
from taiko_bot.makina.native import NativeReadError
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class Courses(unittest.TestCase):
    def player(self, source):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(source=source, rows=4)
        levels = {str(i): 2 * i for i in range(1, 6)}
        for name in ('song_data.json', 'song_data_raw.json'):
            path = w.fx.songs / name
            catalog = json.loads(path.read_text())
            catalog[0].update({f'level_{i}': 2 * i for i in range(1, 6)})
            catalog[1]['shelf_status'] = 1
            catalog[2]['song_name_jp'] = '合成曲 双打'
            if name == 'song_data.json':
                catalog[0]['arcade_availability'] = dict(cn=dict(levels=levels, status='available'),
                                                        overseas=overseas(levels))
                catalog[1]['arcade_availability'] = dict(overseas=overseas({'4': 6}, status='removed_candidate'))
                catalog[2]['arcade_availability'] = dict(overseas=overseas({'4': 6}))
                catalog[3]['arcade_availability'] = dict(cn=dict(levels={'4': 7}, status='available'),
                                                        overseas=overseas({'4': 6}, freshness='unknown'))
            path.write_text(json.dumps(catalog))
        # Only the five courses of song one are playable. The last row
        # conflicts with the national raw shelf and lacks overseas proof.
        w.rows = [dict(w.rows[0], level=i) for i in range(1, 7)] + w.rows[1:]
        c.sync()
        return c, w

    def test_one_song_five_courses_two_sources_and_a_new_week(self):
        expected = {f'song:1:course:{i}' for i in range(1, 6)}
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w = self.player(source)
                c.ask()
                self.assertEqual(c.count(), 0)
                c.sync(*range(1, 10), high_score=960000, full_combo_cnt=1, best_score_rank=5, crown='gold')
                c.ask()
                for kind in ('play', 'growth-pb', 'growth-crown', 'growth-flag'):
                    rows = c.sql('SELECT chart,target_id,reward_week,occurred_at FROM practice_event WHERE kind=?', kind)
                    self.assertEqual({chart for chart, *_ in rows}, expected, (source, kind, rows))
                    self.assertEqual(len(rows), 5)
                    for _, target, week, stamp in rows:
                        self.assertIsNone(target)
                        self.assertEqual(week, ANCHOR)
                        self.assertEqual(stamp, w.now - 15 if source == 'wahlap' else None)
                self.assertEqual(c.sql('SELECT COUNT(slot),SUM(growth) FROM weekly_reward_opportunity'), [(5, 41)])
                self.assertFalse(c.sql('SELECT id FROM practice_target'))
                self.assertFalse(c.sql("SELECT id FROM reward WHERE kind='GoalReward'"))
                c.sync(*range(1, 6))
                c.ask()
                self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 5)
                self.assertEqual(c.count("kind='play'"), 10)
                c.sync(seconds=WEEK)
                c.sync(1, 5)
                c.ask()
                self.assertEqual(c.sql('SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week'),
                                 [(ANCHOR, 5), (ANCHOR + WEEK, 2)])
                self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 12)

    def test_absent_overseas_evidence_cannot_fall_back_to_the_national_shelf(self):
        c, w = self.player('hiroba')
        c.ask()
        path = w.fx.songs / 'song_data.json'
        original = path.read_text()
        rows = json.loads(original)
        for row in rows:
            row.pop('arcade_availability', None)
        path.write_text(json.dumps(rows))
        with self.assertRaisesRegex(NativeReadError, 'unavailable'):
            c.ask()
        c.sync(1, 5, high_score=960000)
        with self.assertRaisesRegex(NativeReadError, 'unavailable'):
            c.ask()
        self.assertFalse(c.sql('SELECT id FROM practice_event'))
        path.write_text(original)
        c.ask()
        self.assertEqual(c.count("kind='play'"), 2)
        self.assertEqual(c.count("kind='growth-pb'"), 2)

    def test_unconfirmed_shelf_is_temporary_not_a_withdrawal(self):
        c, w = self.player('hiroba')
        c.ask()
        w.fx.offer([practice.action(1)])
        w.deliver()
        c.ask()
        query = "SELECT id,status,started_at,baseline FROM practice_target ORDER BY id"
        before = c.sql(query)
        self.assertTrue(before)
        path = w.fx.songs / 'song_data.json'
        rows = json.loads(path.read_text())
        rows[0]['arcade_availability']['overseas']['freshness'] = 'unknown'
        path.write_text(json.dumps(rows))
        c.sync()
        c.ask()
        self.assertEqual(c.sql(query), before)
        rows[0]['arcade_availability']['overseas']['freshness'] = 'live'
        path.write_text(json.dumps(rows))
        c.sync()
        c.ask()
        c.sync(4, high_score=960000)
        c.ask()
        self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"), [(10,)])
        self.assertTrue(all(row[1] == 'completed' for row in c.sql(query)))

    def test_pause_only_affected_courses_and_recheck_on_catalog_repair(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                c, w = self.player(source)
                c.ask()
                # Both the 4th course of song four and the 1st/5th courses
                # of song one change. Only the first song has shelf evidence.
                c.sync(1, 5, 9, high_score=930000)
                c.ask()
                c.sync(1, 9, high_score=940000)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 3)
                self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)
                path = w.fx.songs / 'song_data.json'
                rows = json.loads(path.read_text())
                rows[3]['arcade_availability'] = dict(cn=dict(levels={'4': 6}, status='available'),
                                                        overseas=overseas({'4': 6}))
                path.write_text(json.dumps(rows))
                # No new Publication. Repair must not replay the other charts.
                c.ask()
                c.ask()
                self.assertEqual(c.count("kind='play'"), 5)
                self.assertEqual(c.count("kind='growth-pb'"), 5)
                self.assertEqual(c.count("chart='song:4:course:4' AND kind='play'"), 2)
                self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 3)
                self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 5)

    def test_confirmed_removal_retires_suspended_practice(self):
        c, w = self.player('hiroba')
        c.ask()
        c.sync(9, high_score=940000)
        c.ask()
        path = w.fx.songs / 'song_data.json'
        rows = json.loads(path.read_text())
        for status in ('removed_candidate', 'available_candidate'):
            rows[3]['arcade_availability'] = dict(overseas=overseas({'4': 6}, status=status))
            path.write_text(json.dumps(rows))
            c.ask()
            self.assertFalse(c.count())
        c.sync(9)
        c.ask()
        self.assertEqual(c.count("kind='play'"), 1)
        self.assertEqual(c.count("kind='growth-pb'"), 0)

    def test_suspension_cannot_erase_negative_evidence_or_copy_all_scores(self):
        for complete in (True, False):
            with self.subTest(complete_reset=complete):
                self.check_reset(complete)

    def check_reset(self, complete):
        c, w = self.player('wahlap')
        c.ask()
        w.rows[8]['stage_cnt'] = 0
        if complete:
            w.rows[8].update(high_score=0, clear_cnt=0, crown='none', best_score_rank=0)
        c.sync()
        c.ask()
        reset = json.loads(c.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'"))
        self.assertEqual(reset['floors']['song:4:course:4']['stage_cnt'], 8)
        # Zero plays with a clear still present is an invalid row. It
        # supplies a floor but cannot itself open a replayable interval.
        self.assertEqual(bool(reset.get('shelf')), complete)
        for i in range(1, 10):
            c.sync(9, high_score=820000, clear_cnt=1, crown='silver', best_score_rank=4)
            c.ask()
            self.assertFalse(c.count())
            state = json.loads(c.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'"))
            self.assertEqual(list(state['shelf']), ['song:4:course:4'])
            pending = state['shelf']['song:4:course:4']
            self.assertNotIn('record', pending)
            self.assertEqual(pending['upper'][0] - pending['lower'][0], i + int(complete))
            if not complete:
                self.assertEqual(pending['floor']['stage_cnt'], 8)
        path = w.fx.songs / 'song_data.json'
        rows = json.loads(path.read_text())
        rows[3]['arcade_availability']['cn']['levels']['4'] = 6
        path.write_text(json.dumps(rows))
        c.ask()
        self.assertEqual(c.count("kind='play'"), 1)
        self.assertEqual(c.count(), 1)
        state = json.loads(c.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'"))
        self.assertNotIn('shelf', state)

    def test_delivered_sheet_and_first_play_survive_partial_shelf_recovery_together(self):
        for checkpoint in (True, False):
            with self.subTest(proof_after_delivery=checkpoint):
                self.check_delayed(checkpoint)

    def check_delayed(self, checkpoint):
        c, w = self.player('hiroba')
        c.ask()
        w.fx.offer([practice.action(1)])
        w.deliver()
        sent = w.now
        path = w.fx.songs / 'song_data.json'
        original = path.read_text()
        rows = json.loads(original)
        rows[0]['arcade_availability']['overseas']['freshness'] = 'unknown'
        path.write_text(json.dumps(rows))
        if checkpoint:
            # A new capture with unchanged counters places the lower bound
            # after actual delivery. The first capture predates it.
            c.sync()
        c.sync(4, high_score=960000)
        c.ask()
        self.assertFalse(c.count())
        self.assertFalse(c.sql('SELECT id FROM reward'))
        path.write_text(original)
        c.ask()
        c.ask()
        earned = c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'")
        if checkpoint:
            self.assertEqual(earned, [(10, 10)])
            self.assertEqual(c.sql('SELECT DISTINCT status,started_at FROM practice_target'), [('completed', sent)])
        else:
            self.assertEqual(earned, [])
            self.assertEqual(c.sql("SELECT reward_week FROM practice_event WHERE kind='goal'"), [(None,)])
            self.assertEqual(c.sql("SELECT DISTINCT started_at FROM practice_target"), [(sent,)])
        story, = c.experiences()
        self.assertTrue(story.goal and story.gold)
        self.assertFalse(story.self_chosen)
        self.assertEqual(c.count("kind='play'"), 1)
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
