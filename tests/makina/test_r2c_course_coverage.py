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
