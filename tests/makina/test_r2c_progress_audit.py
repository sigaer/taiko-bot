"""Independent parity checks for publication, evidence, index and album ordering."""
import json
import unittest
from unittest.mock import patch

from experience import iso
import test_r2c_practice as practice
from taiko_bot.makina import achievements, memories, memory_window, progress_index
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.portfolio.bot import PUBLIC_FILES


DAY = 86400


class ProgressAudit(unittest.TestCase):
    setup_world = practice.Practice.setup_world
    ask = practice.Practice.ask
    sync = practice.Practice.sync
    sql = practice.Practice.sql
    scalar = practice.Practice.scalar
    count = practice.Practice.count

    def assets(self):
        return tuple(self.sql(f'SELECT * FROM {table} ORDER BY {key}') for table, key in (
            ('reward', 'id'), ('weekly_reward_opportunity', 'week,chart'),
            ('achievement_unlock', 'achievement_id'), ('inventory_entitlement', 'item_id'),
            ('growth_memory', 'kind')))

    def assert_history(self):
        """Compare the actual permanent entries too. Bounds alone cannot reveal a wrong chart."""
        w = self.w
        with w.engine.ledger.snapshot() as conn:
            args = conn, w.fx.player, w.engine.rules
            expected, proof = achievements.progress(*args)
            counts = json.loads(conn.execute('SELECT counts FROM practice_sync_cursor').fetchone()[0])
            self.assertEqual(dict(expected), counts)
            self.assertTrue(progress_index.audit(*args, deep=True))
            self.assertEqual(progress_index.update(*args), (expected, proof))
            ranks = dict(memories.practice_memories(*args, memories.PRACTICE_GOALS))
            for goals, reader in ((memories.GOAL_NODES, memories._goal_moments),
                                  (memories.CROWN_NODES, memories._crown_moments)):
                groups = reader(conn, w.fx.player)
                for key, number in goals.items():
                    if len(groups[key]) >= number:
                        ranks[key] = memories.milestone(groups[key], number)
            keys = memories.PRACTICE_GOALS.keys() | memories.GOAL_NODES.keys() | memories.CROWN_NODES.keys()
            actual = {key: (at, chart) for key, at, chart in conn.execute(
                'SELECT kind,occurred_at,chart FROM growth_memory') if key in keys}
            self.assertEqual(actual, {key: (moment.at, moment.chart) for key, moment in ranks.items()})
            return counts

    def test_deep_audit_also_rejects_a_wrong_chart_with_unchanged_upper_bound(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, high_score=930000)
        self.ask()
        with w.engine.ledger.transaction() as conn:
            args = conn, w.fx.player, w.engine.rules
            self.assertTrue(progress_index.audit(*args, deep=True))
            conn.execute("UPDATE growth_memory SET chart='song:3:course:4' WHERE kind='score'")
            self.assertTrue(progress_index.audit(*args))
            self.assertFalse(progress_index.audit(*args, deep=True))
            conn.execute("UPDATE growth_memory SET chart='song:1:course:4' WHERE kind='score'")
            self.assertTrue(progress_index.audit(*args, deep=True))

    def test_thousands_of_facts_in_one_publication_cross_real_batch_and_chart_boundaries(self):
        # Four facts per chart, one practice. No event or score row is inserted by hand.
        charts = 1027
        w = self.setup_world(rows=charts)
        songs = list(range(1, charts + 1))
        catalog = [dict(id=i, song_name=f'合成曲 {i}', shelf_status=0, level_4=6) for i in songs]
        for filename in PUBLIC_FILES[:2]:
            (w.fx.songs / filename).write_text(json.dumps(catalog), encoding='utf-8')
        self.ask()
        self.sync(*songs, high_score=950000, best_score_rank=5, full_combo_cnt=1, crown='gold')
        with patch.object(progress_index, '_events', wraps=progress_index._events) as read:
            self.ask()
            self.assertGreaterEqual(read.call_count, 3)
        self.assertEqual(self.count(), 4 * charts)
        self.assertEqual(self.scalar('SELECT COUNT(DISTINCT publication) FROM practice_event'), 1)
        self.assertEqual(self.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 12)
        counts = self.assert_history()
        self.assertEqual([counts[key] for key in ('practice', 'score', 'fc')], [charts] * 3)
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='fc10'"),
                         [(w.now - 15, '')])
        before = self.assets()
        self.ask()
        self.assertEqual(self.assets(), before)

    def test_late_tied_charts_repair_dates_and_remove_unsupported_firsts_together(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, seconds=WEEK + DAY, high_score=971000, full_combo_cnt=1, crown='gold')
        self.ask()
        self.assert_history()
        milestones = "SELECT kind,occurred_at,chart FROM growth_memory WHERE kind IN ('practice','score','fc')"
        self.assertEqual(self.sql(milestones + ' ORDER BY kind'),
                         [(key, w.now - 15, 'song:1:course:4') for key in ('fc', 'practice', 'score')])
        earned = set(self.sql('SELECT achievement_id,unlocked_at FROM achievement_unlock'))
        older = ANCHOR + DAY
        self.sync(2, 3, high_score=934000, full_combo_cnt=1, crown='gold', update_datetime=iso(older))
        self.ask()
        self.assert_history()
        self.assertEqual(self.sql(milestones + ' ORDER BY kind'),
                         [(key, older, '') for key in ('fc', 'practice', 'score')])
        self.assertEqual(self.sql("SELECT reward_week,COUNT(*) FROM practice_event WHERE kind='play' "
                                  "GROUP BY reward_week ORDER BY reward_week"), [(ANCHOR, 2), (ANCHOR+WEEK, 1)])
        self.assertTrue(earned <= set(self.sql('SELECT achievement_id,unlocked_at FROM achievement_unlock')))
        before = self.assets()
        self.ask()
        self.assertEqual(self.assets(), before)

    def test_equal_time_on_a_later_publication_remains_a_tie_after_an_interrupted_write(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, high_score=932000, full_combo_cnt=1, crown='gold')
        self.ask()
        first = w.now - 15
        self.assertEqual(self.assert_history()['fc'], 1)
        before = self.assets()
        index = 'SELECT * FROM makina_progress ORDER BY kind,name'
        previous = self.sql(index)
        self.sync(2, high_score=932000, full_combo_cnt=1, crown='gold', update_datetime=iso(first))
        save = memory_window.Window.save

        def interrupt(window):
            save(window)
            raise RuntimeError('interruption after album write')

        with w.fx.reader.grant(w.fx.actor) as grant, patch.object(memory_window.Window, 'save', interrupt):
            with self.assertRaisesRegex(RuntimeError, 'interruption after album write'):
                w.engine.execute(grant, now=w.now, validate=grant.verify)
        self.assertEqual(self.count("kind='play'"), 1)
        self.assertEqual(self.sql(index), previous)
        self.assertEqual(self.assets(), before)
        self.assert_history()
        self.ask()
        self.assertEqual(self.assert_history()['fc'], 2)
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertEqual(self.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)
        self.assertEqual(self.sql("SELECT kind,occurred_at,chart FROM growth_memory "
                                  "WHERE kind IN ('practice','score','fc') ORDER BY kind"),
                         [(key, first, '') for key in ('fc', 'practice', 'score')])
        repaired = self.assets()
        self.ask()
        self.assertEqual(self.assets(), repaired)

    def test_disjoint_uncertain_ranges_do_not_obscure_an_earlier_dated_first(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, high_score=847000)
        self.ask()
        self.assert_history()
        score = "SELECT occurred_at,chart FROM growth_memory WHERE kind='score'"
        exact = w.now - 15
        self.assertEqual(self.sql(score), [(exact, 'song:1:course:4')])
        self.sync(2, 3, high_score=935000, stage_cnt=11, seconds=WEEK)
        self.ask()
        self.assert_history()
        self.assertEqual(self.count("kind='growth-pb' AND occurred_at IS NULL AND reward_week IS NULL "
                                    f'AND interval_start > {exact}'), 2)
        self.assertEqual(self.sql(score), [(exact, 'song:1:course:4')])
        self.assertEqual(self.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity "
                                  "GROUP BY week ORDER BY week"), [(ANCHOR, 1), (ANCHOR+WEEK, 2)])

    def test_overlapping_late_play_obscures_the_chart_but_not_the_proven_date_limit(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, high_score=935000, stage_cnt=11, seconds=WEEK)
        self.ask()
        self.assert_history()
        score = "SELECT occurred_at,chart FROM growth_memory WHERE kind='score'"
        self.assertEqual(self.sql(score), [(None, 'song:1:course:4')])
        exact = ANCHOR + DAY
        self.assertEqual(self.count("kind='growth-pb' AND occurred_at IS NULL AND reward_week IS NULL "
                                    f'AND interval_start < {exact} AND interval_end > {exact}'), 1)
        self.sync(2, 3, high_score=847000, update_datetime=iso(exact))
        self.ask()
        self.assertEqual(self.assert_history()['score'], 3)
        self.assertEqual(self.sql(score), [(None, '')])
        album = json.loads(self.scalar("SELECT value FROM makina_progress WHERE kind='account' AND name='album'"))
        self.assertEqual(album['bounds']['score'], exact)
        self.assertEqual(self.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity "
                                  "GROUP BY week ORDER BY week"), [(ANCHOR, 2), (ANCHOR+WEEK, 1)])

    def test_repricing_never_occurs_on_an_index_lagging_behind_a_rollback(self):
        w = self.setup_world(offer=True)
        self.ask()
        self.sync(2, high_score=901000)
        self.ask()
        self.assert_history()
        previous = self.sql('SELECT * FROM makina_progress')
        self.sync(2, 3, 4, 5, 6, 8, 19, high_score=971000, best_score_rank=5, full_combo_cnt=1,
                  stage_cnt=10, crown='gold', seconds=2 * DAY)
        self.ask()
        self.assertGreater(self.count("kind='gold'"), 0)
        self.assertGreater(self.count("kind='goal'"), 1)
        expected = self.assert_history()
        before = self.assets()
        events = self.sql('SELECT * FROM practice_event ORDER BY id')
        # Keep real facts and payments. A writer that predates the index leaves its old rows alone.
        with w.engine.ledger.transaction() as conn:
            conn.execute('DELETE FROM makina_progress')
            conn.executemany('INSERT INTO makina_progress VALUES(?,?,?,?)', previous)
            conn.execute('UPDATE practice_sync_cursor SET version=?', (json.dumps(['durable-goals/3']),))
            self.assertFalse(progress_index.audit(conn, w.fx.player, w.engine.rules))
        with patch.object(progress_index, 'BATCH', 1):
            self.ask()
        self.assertEqual(self.assert_history(), expected)
        self.assertEqual(self.sql('SELECT * FROM practice_event ORDER BY id'), events)
        self.assertEqual(self.assets(), before)
        with w.engine.ledger.transaction() as conn:
            args = conn, w.fx.player, w.engine.rules
            with patch.object(progress_index, 'BATCH', 3):
                self.assertEqual(progress_index.update(*args, rebuild=True), achievements.progress(*args))
        self.assertEqual(self.assert_history(), expected)
        self.assertEqual(self.assets(), before)

    def test_earlier_legacy_evidence_restores_a_first_without_duplicating_an_entitlement(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, high_score=934000, seconds=3 * DAY)
        self.ask()
        self.assertEqual(self.assert_history()['practice'], 1)
        awards = self.sql('SELECT * FROM reward ORDER BY id')
        original = self.sql("SELECT * FROM achievement_unlock WHERE achievement_id='practice_1'")
        self.assertTrue(original)
        earliest = ANCHOR + DAY
        with w.engine.ledger.transaction() as conn:
            # A delayed pre-continuous import, including two proofs for one mission
            # and a rejected earlier record that cannot change the first play.
            for song, grade in ((2, 'A'), (3, 'C')):
                spec = json.dumps(dict(category='discovery', chart=f'song:{song}:course:4'))
                mid = conn.execute("INSERT INTO mission(player,week,spec,status,pending_evidence) "
                                   "VALUES(?,?,?,'completed',0)", (w.fx.player, ANCHOR, spec)).lastrowid
                for copy in range(2):
                    conn.execute("""INSERT INTO evidence_event(player,week,mission_id,publication,reference,grade,
                        achieved,reason,occurred_at,observed_at,rule_version) VALUES(?,?,?,?,?,?,?,'',?,?,'legacy')""",
                                 (w.fx.player, ANCHOR, mid, f'archive/{copy}', f'old/{song}', grade,
                                  int(grade == 'A'), iso(earliest if grade == 'A' else earliest - 100), w.now))
            self.assertFalse(progress_index.audit(conn, w.fx.player, w.engine.rules))
        self.sync()
        self.ask()
        counts = self.assert_history()
        self.assertEqual((counts['practice'], counts['exploration'], counts['score']), (2, 1, 1))
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='practice'"),
                         [(earliest, 'song:2:course:4')])
        self.assertEqual(self.sql("SELECT * FROM achievement_unlock WHERE achievement_id='practice_1'"), original)
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), awards)

    def test_hiroba_overlapping_captures_can_identify_a_week_without_inventing_a_day(self):
        w = self.setup_world(source='hiroba', now=ANCHOR + DAY - 15)
        self.ask()
        self.sync(1, 2, seconds=90, high_score=930000, full_combo_cnt=1, crown='gold')
        self.ask()
        self.assertEqual(self.assert_history()['practice'], 2)
        query = "SELECT value FROM makina_progress WHERE kind='account' AND name='progress'"
        self.assertEqual(json.loads(self.scalar(query))['days'], [])
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='practice'"),
                         [(None, '')])
        self.assertEqual(self.count("kind='play' AND occurred_at IS NULL AND reward_week IS NOT NULL"), 2)
        self.sync(2, 3, seconds=90, high_score=935000)
        self.ask()
        self.assertEqual(self.assert_history()['practice'], 4)
        day = (w.now + 28800) // DAY
        self.assertEqual(json.loads(self.scalar(query))['days'], [day])
        self.sync(2, seconds=WEEK, high_score=945000)
        self.ask()
        self.assertEqual(self.assert_history()['practice'], 5)
        self.assertEqual(json.loads(self.scalar(query))['days'], [day])
        self.assertEqual(self.count("kind='play' AND occurred_at IS NULL AND reward_week IS NULL"), 1)
        self.assertEqual(self.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 3)
