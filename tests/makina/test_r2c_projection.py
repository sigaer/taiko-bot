"""Cross-check an independent player journey and every incremental watermark against full replay."""
import asyncio
import json
import os
import random
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from taiko_bot.makina import achievements, memories, progress_index
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.reward_weeks import WEEK

DAY = 86400


class Projection(unittest.TestCase):
    def setup_world(self, *, recommendations=False):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.w = w = World(folder.name, delivered=recommendations, empty=not recommendations)
        if not recommendations:
            w.rows = [dict(song_no=song, level=4, high_score=820000, stage_cnt=7,
                           best_score_rank=4, clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0,
                           crown='silver', update_datetime=iso(ANCHOR - 20000)) for song in range(1, 20)]
        w.now = ANCHOR + 3600
        w.publish(w.now - 10)
        self.ask('makina')
        return w

    def ask(self, command):
        return asyncio.run(self.w.command(command))

    def snapshot(self, sql):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(r) for r in conn.execute(sql)]

    def assert_projection(self):
        w = self.w
        with w.engine.ledger.snapshot() as conn:
            args = conn, w.fx.player, w.engine.rules
            self.assertTrue(progress_index.audit(*args))
            expected, proof = achievements.progress(*args)
            row = conn.execute('SELECT counts FROM practice_sync_cursor WHERE player=?', (w.fx.player,)).fetchone()
            actual = json.loads(row[0])
            self.assertEqual({k: n for k, n in expected.items() if n}, {k: n for k, n in actual.items() if n})
            return expected, proof

    def play(self, songs, gain=0, wait=600):
        w = self.w
        w.now += wait
        for song in songs:
            row = w.rows[song - 1]
            row.update(stage_cnt=row['stage_cnt']+1, update_datetime=iso(w.now - 20),
                       high_score=min(1000000, row['high_score'] + gain))
        w.publish(w.now - 2)
        self.ask('makina 结算')
        return self.assert_projection()

    def test_self_only_annual_journey_uses_real_outings_and_a_single_account(self):
        w = self.setup_world()
        self.assertEqual(self.snapshot('SELECT count(*) FROM practice_target'), [(0,)])
        self.assertEqual(w.engine.rebuild(w.fx.player), dict(exp=0, sand=0, bond=0))
        self.play([1, 2, 3], 890)
        self.assertIn('820,890', self.ask('makina 成长对照'))
        self.assertIn('自主练习', self.ask('makina 本周练习记录'))
        self.assertIn('自主练习', self.ask('makina 奖励'))
        self.assertIn('合成曲', self.ask('makina 自主练习'))
        self.assertIn('合成曲', self.ask('makina 个人回忆'))
        event = self.snapshot("SELECT min(id) FROM practice_event WHERE kind='play'")[0][0]
        self.assertIn('合成曲 1', self.ask(f'makina 加入清单 自主 {event}'))
        self.assertEqual(self.snapshot('SELECT target_id FROM practice_checklist'), [(None,)])
        self.play([1], 100)
        self.assertEqual(self.snapshot("SELECT count(*) FROM growth_memory WHERE kind='checklist'"), [(1,)])
        self.play([1], 100, WEEK+2*DAY)
        self.assertGreater(w.engine.rebuild(w.fx.player)['bond'], 0)
        self.assertIn('合成曲', self.ask('makina 回信'))
        self.play([1], wait=22*DAY)
        self.assertIn('12 月月报', self.ask('makina 月报'))
        w.now = ANCHOR + 5*WEEK  # February 1, after the second calendar month closes.
        self.assertIn('1 月月报', self.ask('makina 月报'))
        w.now = ANCHOR + 13*WEEK
        self.ask('makina')
        self.assertIn('第 1 章', self.ask('makina 季度 1'))
        w.now = ANCHOR + 366*DAY
        self.ask('makina')
        letter = self.ask('makina 周年')
        self.assertIn('1 周年', letter)
        self.assertNotIn('起点没有留下完整记录', letter)
        self.assertNotIn('第一份推荐', letter)
        years = self.snapshot("SELECT payload FROM makina_review WHERE kind='year'")
        self.assertEqual(len(years), 1)
        year = json.loads(years[0][0])
        self.assertEqual((year['records'], year['charts'], year['goals'], year['golds']), (6, 3, 0, 0))
        self.assertEqual(year['favorite']['chart'], 'song:1:course:4')
        self.assertEqual(self.snapshot('SELECT count(*) FROM practice_target'), [(0,)])
        self.assertEqual(self.snapshot("SELECT count(*) FROM reward WHERE kind='GoalReward'"), [(0,)])
        self.assertEqual(self.snapshot("SELECT count(slot),sum(growth) FROM weekly_reward_opportunity"), [(5, 41)])
        self.assert_projection()

    def test_repeated_plays_without_pb_do_not_invent_milestones(self):
        w = self.setup_world()
        for _ in range(6):
            counts, _ = self.play([1], wait=WEEK)
        self.assertEqual((counts['practice'], counts['replay'], counts['score']), (6, 1, 0))
        self.assertEqual(self.snapshot("SELECT DISTINCT kind FROM practice_event"), [('play',)])
        self.assertNotIn('刷新最佳', self.ask('makina 共同经历'))
        self.assertNotIn('已达成目标', self.ask('makina 本周练习记录'))
        self.assertGreater(w.engine.rebuild(w.fx.player)['bond'], 0)
        self.assertEqual(self.snapshot('SELECT count(slot) FROM weekly_reward_opportunity'), [(6,)])
        self.assertIn('合成曲 1', self.ask('makina 回信'))

    def test_new_earlier_play_repairs_first_day_and_dated_firsts_without_reunlocking(self):
        w = self.setup_world()
        for i in range(10):
            self.play([1], 310, wait=(3 if not i else 1)*DAY)
        original = self.snapshot("SELECT kind,item_id FROM growth_memory WHERE kind='days10'")
        self.assertEqual(len(original), 1)
        w.now += 600
        first = ANCHOR + DAY
        w.rows[1].update(stage_cnt=8, high_score=838000, update_datetime=iso(first))
        w.publish(w.now - 5)
        self.ask('makina 结算')
        self.assertEqual(self.snapshot("SELECT chart,occurred_at FROM growth_memory WHERE kind='practice'"),
                         [('song:2:course:4', first)])
        self.assertEqual(self.snapshot("SELECT chart,occurred_at FROM growth_memory WHERE kind='score'"),
                         [('song:2:course:4', first)])
        self.assertEqual(self.snapshot("SELECT item_id FROM growth_memory WHERE kind='days10'"),
                         [(f'day/{ANCHOR + 11*DAY}',)])
        with w.engine.ledger.snapshot() as conn:
            self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))

    def test_late_relative_to_last_sync_but_later_than_firsts_does_not_replay_album(self):
        w = self.setup_world()
        self.play([1], 300)
        self.play([3], 700, wait=WEEK)
        w.rows[1].update(stage_cnt=8, high_score=828000, update_datetime=iso(w.now - DAY))
        w.now += 600
        w.publish(w.now - 5)
        with patch.object(memories, 'practice_memories', side_effect=AssertionError('whole practice history')), \
                patch.object(memories, '_crown_moments', side_effect=AssertionError('whole crown history')):
            self.ask('makina 结算')
        self.assertEqual(self.snapshot("SELECT COUNT(*) FROM practice_event WHERE kind='play'"), [(3,)])
        with w.engine.ledger.snapshot() as conn:
            self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))

    def test_first_score_after_many_unchanged_attempts_checks_only_new_evidence(self):
        w = self.setup_world()
        for _ in range(6):
            self.play([1])
        previous = self.snapshot("SELECT MAX(id) FROM practice_event")[0][0]
        with patch.object(memories, 'practice_memories', wraps=memories.practice_memories) as read:
            self.play([1, 2], 1800)
        self.assertEqual([call.kwargs['after'] for call in read.call_args_list], [previous])
        self.assertEqual(self.snapshot("SELECT chart,occurred_at FROM growth_memory WHERE kind='score'"),
                         [('', w.now - 20)])  # both PBs share a clock, never invent the first chart
        with w.engine.ledger.snapshot() as conn:
            self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))

    def test_random_changes_rebuild_and_corruption_detection(self):
        rng = random.Random(251426)
        w = self.setup_world(recommendations=True)
        player = w.fx.player
        with patch.object(progress_index, 'BATCH', 4):
            for step in range(20):
                # Goals, aliases, PB, rank, commission, disjoint crown and repeated
                # exposure share a Publication. Exercise batch cuts inside a single group.
                songs = rng.sample(range(1, 19), rng.randint(1, 11))
                for number in songs:
                    row = w.rows[number - 1]
                    if step % 3 == 0:
                        row.update(full_combo_cnt=row['full_combo_cnt']+1, best_score_rank=5)
                    if step > 12:
                        row.update(dondaful_combo_cnt=row['dondaful_combo_cnt']+1, best_score_rank=8)
                expected = self.play(songs, rng.choice([0, 200, 80800, 41000]), rng.choice([1000, WEEK, 2*DAY]))
                if step % 5 == 0:
                    w.fx.offer(w.pool())
                    w.deliver()
                    self.ask('makina')
                    self.assert_projection()
            assets = self.snapshot('SELECT * FROM reward ORDER BY id')
            indexed = self.snapshot('SELECT * FROM makina_progress ORDER BY kind,name')
            with w.engine.ledger.transaction() as conn:
                args = conn, player, w.engine.rules
                self.assertTrue(progress_index.audit(*args, deep=True))
                conn.execute("UPDATE makina_progress SET value='{}' WHERE kind='account' AND name='album'")
                self.assertFalse(progress_index.audit(*args, deep=True))
                self.assertEqual(progress_index.update(*args, rebuild=True), expected)
                self.assertTrue(progress_index.audit(*args, deep=True))
                conn.execute("UPDATE makina_progress SET value='{}' WHERE kind='chart'")
                self.assertFalse(progress_index.audit(*args, deep=True))
                conn.execute("UPDATE makina_progress SET value='{}' WHERE kind='account'")
                self.assertFalse(progress_index.audit(*args))
                conn.execute("DELETE FROM makina_progress WHERE kind='account'")
                self.assertFalse(progress_index.audit(*args))
                self.assertEqual(progress_index.update(*args, rebuild=True), expected)
                self.assertTrue(progress_index.audit(*args))
            self.assertEqual(self.snapshot('SELECT * FROM reward ORDER BY id'), assets)
            self.assertEqual(self.snapshot('SELECT * FROM makina_progress ORDER BY kind,name'), indexed)

    def test_return_after_an_old_binary_closed_a_week_outside_the_rolling_repair_window(self):
        from taiko_bot.makina import bond_catalog, growth_sync, weekly_budget
        w = self.setup_world()
        prior = self.snapshot(f'SELECT rules FROM cycle WHERE week={ANCHOR}')
        old = ANCHOR + WEEK
        # Leave the new anchor alone. Exercise an older writer's frozen
        # schema and closure with no publication left for restoration.
        with patch.object(bond_catalog, 'SCHEDULE', ()), patch.object(growth_sync, 'VERSION', 'durable-goals/3'):
            self.play([1, 2, 3], wait=WEEK)
            self.play([], wait=(weekly_budget.REPAIR_WEEKS + 2) * WEEK)
        frozen = json.loads(self.snapshot(f'SELECT rules FROM cycle WHERE week={old}')[0][0])
        self.assertNotIn('weekly_bond', frozen)
        self.assertLess(self.snapshot(f'SELECT sum(bond) FROM reward WHERE week={old}')[0][0], 2)
        plays = self.snapshot('SELECT * FROM practice_event ORDER BY id')
        self.ask('makina 结算')
        self.assertEqual(self.snapshot(f'SELECT sum(bond) FROM reward WHERE week={old}'), [(2,)])
        self.assertEqual(self.snapshot('SELECT * FROM practice_event ORDER BY id'), plays)
        self.assertEqual(self.snapshot(f'SELECT rules FROM cycle WHERE week={ANCHOR}'), prior)
        filled = json.loads(self.snapshot(f'SELECT rules FROM cycle WHERE week={old}')[0][0])
        self.assertEqual(filled.pop('weekly_bond')['cap'], 4)
        self.assertEqual(filled, frozen)
        assets = self.snapshot('SELECT * FROM reward ORDER BY id')
        self.ask('makina 结算')
        self.assertEqual(self.snapshot('SELECT * FROM reward ORDER BY id'), assets)
        self.assert_projection()

    def test_settlement_with_no_new_event_never_reopens_the_full_reference(self):
        w = self.setup_world(recommendations=True)
        self.play([1, 3, 2, 9], 1500)
        before = self.snapshot('SELECT * FROM makina_progress ORDER BY kind,name')
        with patch.object(achievements, 'progress', side_effect=AssertionError('full replay')), \
                patch.object(progress_index, '_events', side_effect=AssertionError('unnecessary replay')):
            w.now += 300
            w.publish(w.now - 10)
            self.ask('makina 结算')
        self.assertEqual(self.snapshot('SELECT * FROM makina_progress ORDER BY kind,name'), before)
        self.assert_projection()
