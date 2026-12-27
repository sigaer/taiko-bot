"""Real Publications, native authorization and the sole growth ledger. No live player or sender."""
import asyncio
from copy import deepcopy
import json
import os
import tempfile
import unittest

from experience import World, iso
from test_native import NativeFixture, action
from taiko_bot.makina import goal_rewards, shared_experience
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.reward_weeks import WEEK
from taiko_bot.makina.shared_experience_evidence import verify
from taiko_bot.makina.shared_experience_query import _FACTS


class Practice(unittest.TestCase):
    def setup_world(self, *, source='wahlap', rows=22, now=ANCHOR + 600, offer=False):
        directory = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(directory.cleanup)
        self.w = w = World(directory.name, empty=not offer, source=source, delivered=offer)
        if source == 'manual':
            (w.fx.root / 'manual').mkdir()
            w.fx = NativeFixture(w.fx.root / 'manual', player='980000000000000001', source=source)
        if not offer:
            for song in range(1, rows + 1):
                w.rows.append(dict(song_no=song, level=4, stage_cnt=8, high_score=820000,
                                   best_score_rank=4, clear_cnt=1, full_combo_cnt=0,
                                   dondaful_combo_cnt=0, crown='silver', update_datetime=iso(now - 900)))
        w.now = now
        w.publish(now - 10)
        return w

    def ask(self, text='makina 结算'):
        return asyncio.run(self.w.command(text))

    def sync(self, *songs, seconds=300, **changes):
        w = self.w
        w.now += seconds
        for song in songs:
            row = w.rows[song - 1]
            row.update(stage_cnt=row['stage_cnt'] + 1, update_datetime=iso(w.now - 15))
            row.update(changes)
        w.publish(w.now - 5)

    def sql(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def scalar(self, query, *args):
        result, = self.sql(query, *args)
        value, = result
        return value

    def count(self, where='1=1'):
        return self.scalar('SELECT COUNT(*) FROM practice_event WHERE ' + where)

    def experiences(self):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            return shared_experience.recent(conn, grant, w.now, limit=48)

    def test_from_first_visit_no_history_no_offer_and_no_hidden_goal(self):
        w = self.setup_world()
        self.sync(1, 2, 3, high_score=899999, full_combo_cnt=1)
        self.ask('makina')
        self.assertEqual((self.count(), self.scalar('SELECT count(*) FROM reward')), (0, 0))
        anchor = self.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'")
        self.assertEqual(json.loads(anchor)['first'], w.fx.publication['commitId'])
        self.sync(1, high_score=933400, best_score_rank=5, dondaful_combo_cnt=1)
        self.ask()
        self.assertEqual(self.sql('SELECT kind, target_id,reward_week FROM practice_event ORDER BY id'),
                         [(k, None, ANCHOR) for k in ['play', 'growth-pb', 'growth-flag', 'growth-crown']])
        self.assertEqual(self.scalar('SELECT count(*) FROM weekly_reward_opportunity WHERE slot=1'), 1)
        for table in ('practice_target', 'practice_observation', 'practice_target_exposure', 'practice_delivery_sync'):
            self.assertEqual(self.scalar('SELECT count(*) FROM ' + table), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 0)
        self.assertTrue(all(json.loads(raw)['action'] is None for raw, in self.sql('SELECT spec FROM practice_event')))
        self.assertTrue(self.scalar('SELECT count(*) FROM personal_memory'))
        story, = self.experiences()
        self.assertTrue(story.self_chosen and story.play_id)
        self.assertEqual((story.pb_delta, story.crown, story.goal, story.gold), (33401, 'dondaful_combo', False, False))
        with w.engine.ledger.snapshot() as conn:
            facts = [dict(r) for r in conn.execute(_FACTS + '1=1', (w.fx.player,))]
        for fact in facts:
            self.assertIsNotNone(verify(fact))
            self.assertIsNone(verify(dict(fact, reward_week=ANCHOR-WEEK)))
            self.assertIsNone(verify(dict(fact, target_id=42)))
        self.sync()
        self.ask()
        self.ask()
        self.assertEqual(self.count(), 4)

    def test_no_pb_repetition_and_same_week_cap_do_not_stop_memories(self):
        w = self.setup_world()
        self.ask()
        self.sync(*range(1, 13))
        self.ask()
        before = w.engine.rebuild(w.fx.player)
        self.assertEqual(self.sql('SELECT count(slot),sum(growth) FROM weekly_reward_opportunity'), [(12, 100)])
        self.assertEqual(self.sql("SELECT sum(exp),sum(sand) FROM reward WHERE kind='WeeklyTier'"), [(100, 80)])
        self.sync(1, 13, high_score=909087, full_combo_cnt=1)
        self.ask()
        self.assertEqual(w.engine.rebuild(w.fx.player), before)
        self.assertEqual(self.count("kind='play'"), 14)
        self.assertEqual(self.count("kind='growth-pb'"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM personal_memory WHERE chart='song:13:course:4'"), 1)
        self.assertEqual(self.sql('SELECT count(*),count(slot) FROM weekly_reward_opportunity'), [(13, 12)])
        self.sync(1, seconds=WEEK)
        self.ask()
        self.assertEqual(self.count("kind='growth-pb'"), 2)
        self.assertEqual(self.scalar('SELECT count(*) FROM weekly_reward_opportunity WHERE week=? AND slot=1',
                                     ANCHOR + WEEK), 1)
        w.now += WEEK
        self.ask()
        bond = self.sql('SELECT week,sum(bond) FROM reward GROUP BY week ORDER BY week')
        self.assertTrue(any(b for _, b in bond))
        self.assertTrue(all(0 <= b <= 4 for _, b in bond))

    def test_mixed_delivery_orders_pass_then_gold_and_unrelated_refresh(self):
        w = self.setup_world()
        self.ask()
        self.sync(1)
        self.ask()
        w.fx.offer([action(1), action(2)])
        w.deliver()
        self.ask()
        self.assertEqual(self.count("kind='goal'"), 0)
        self.sync(1, 2, 3, high_score=892000)
        self.ask()
        before = self.count()
        self.sync(4)
        self.ask()
        self.assertEqual(self.count(), before + 1)
        self.sync(1, 2, high_score=900000)
        self.ask()
        # Two official PB cards also carry one non-paying replay alias each.
        self.assertEqual(self.sql("SELECT json_extract(spec,'$.behavior_category'),count(*) FROM practice_event "
                                  "WHERE kind='goal' GROUP BY 1 ORDER BY 1"), [('replay', 2), ('score_growth', 2)])
        self.sync(1, 2, high_score=955000)
        self.ask()
        self.assertEqual(self.count("kind='gold'"), 2)
        with w.engine.ledger.snapshot() as conn:
            facts = list(goal_rewards.facts(conn, w.fx.player))
        self.assertEqual([f['gold'] for f in facts], [False, False, True, True])
        self.assertEqual(self.sql('SELECT count(slot),count(distinct chart) FROM weekly_reward_opportunity'), [(4, 4)])
        self.assertEqual(self.count("kind='play'"), 9)
        self.assertEqual(sum(x.self_chosen for x in self.experiences()), 3)
        amount = self.scalar("SELECT sum(exp) FROM reward WHERE kind='GoalReward'")
        self.assertTrue(0 < amount <= 100)
        # A different delivery and then another real play cannot mint another weekly slot.
        w.fx.offer([action(1), action(2)])
        w.deliver()
        self.sync(1)
        self.ask()
        self.assertEqual(self.scalar("SELECT sum(exp) FROM reward WHERE kind='GoalReward'"), amount)
        self.assertEqual(self.scalar("SELECT count(slot) FROM weekly_reward_opportunity"), 4)

    def test_one_dated_play_does_not_assign_a_multi_play_milestone_to_a_week(self):
        w = self.setup_world(now=ANCHOR + 12 * WEEK - 3600)
        self.ask('makina')
        self.sync(1, seconds=5 * 3600, stage_cnt=10, high_score=940000, best_score_rank=5, full_combo_cnt=2)
        self.ask()
        row, = self.experiences()
        self.assertEqual(row.play_week, ANCHOR + 12 * WEEK)
        self.assertIsNone(row.reward_week)
        self.assertEqual(w.engine.rebuild(w.fx.player)['exp'], 5)
        self.assertEqual(self.sql('SELECT count(slot) FROM weekly_reward_opportunity'), [(1,)])
        text = self.ask('makina 共同经历')
        self.assertIn('突破发生在哪周还不确定', text)
        self.assertNotIn('未计入周奖励', text)

    def test_missing_chart_never_means_no_prior_play(self):
        w = self.setup_world(rows=1)
        self.ask()
        w.now += 1200
        for song, count, at in [(2, 1, w.now - 10), (3, 9, w.now - 5), (4, 1, w.now - 2400), (5, 20, None)]:
            w.rows.append(dict(w.rows[0], song_no=song, stage_cnt=count, full_combo_cnt=1,
                               update_datetime=iso(at) if at else None))
        w.publish(w.now - 1)
        self.ask()
        self.assertEqual(self.sql("SELECT chart FROM practice_event WHERE kind='play' ORDER BY chart"),
                         [('song:2:course:4',), ('song:3:course:4',)])
        self.assertEqual(self.count("kind='growth-pb'"), 0)
        items = {x.chart: x for x in self.experiences()}
        self.assertTrue(items['song:2:course:4'].first_play)
        self.assertEqual(items['song:2:course:4'].crown, 'full_combo')
        self.assertFalse(items['song:3:course:4'].first_play)
        self.assertIsNone(items['song:3:course:4'].crown)

    def test_deletion_reset_ambiguity_correction_and_restoration(self):
        w = self.setup_world(rows=4)
        self.ask()
        saved = deepcopy(w.rows)
        w.rows[0]['stage_cnt'] = 1
        w.rows[1]['high_score'] = 900100
        w.rows.pop()
        w.rows.append(dict(w.rows[2]))
        self.sync()
        self.ask()
        self.assertEqual(self.count(), 0)
        w.rows = saved
        self.sync(3, 4)
        self.ask()
        self.assertEqual(self.count(), 0)
        self.sync(1, 2, 3, 4, high_score=901000)
        self.ask()
        self.assertEqual(self.count("kind='play'"), 3)  # the prior correction raised chart 2's floor
        self.sync(2, high_score=910000)
        self.ask()
        self.assertEqual(self.count("kind='play'"), 4)

    def test_delivery_does_not_turn_a_deleted_score_and_a_one_play_restore_into_a_debut(self):
        w = self.setup_world(rows=2)
        self.ask()
        w.fx.offer([action(1)])
        w.deliver()
        self.ask()
        known = deepcopy(w.rows)
        w.rows = []
        self.sync()
        self.ask()
        w.rows = [dict(row, stage_cnt=0) for row in known]
        self.sync(1, 2, high_score=980000, full_combo_cnt=1)
        self.ask()
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.sql('SELECT * FROM weekly_reward_opportunity'))
        w.rows = known
        self.sync()
        self.ask()
        self.assertEqual(self.count(), 0)
        self.sync(1, 2, high_score=981000, full_combo_cnt=1)
        self.ask()
        self.assertEqual(self.count(), 0)  # even this may have just restored older maxima
        self.sync(1, 2, high_score=982000)
        self.ask()
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertTrue(all(not item.first_play for item in self.experiences()))
        self.assertEqual(self.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)

    def test_conflicting_head_neither_pays_nor_poisons_new_scores_after_clean_baseline(self):
        w = self.setup_world(rows=3)
        self.ask()
        w.fx.offer([action(1)])
        w.deliver()
        self.ask()
        before = deepcopy(w.rows)
        self.sync(1, 2, high_score=982000, _duplicate_chart=True)
        self.ask()
        self.assertEqual(self.count(), 0)
        raw, = self.sql("SELECT observation FROM practice_observation WHERE chart='song:1:course:4'")[0]
        observed = json.loads(raw)
        self.assertEqual(observed['state'], 'ambiguous')
        self.assertTrue(all(value is None for value in observed['record'].values()))
        self.assertEqual(observed['counterFloor']['high_score'], 820000)
        w.rows = before
        self.sync()
        self.ask()
        self.assertEqual(self.count(), 0)
        self.sync(1, 2, high_score=910000)
        self.ask()
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertEqual(self.count("kind='growth-pb'"), 2)
        self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='score_growth'"), 1)
        self.assertEqual(self.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'"), 1)

    def test_late_week_undated_and_cross_week_multiple(self):
        w = self.setup_world()
        self.ask()
        self.sync(1, high_score=900000)
        self.sync(1, high_score=900200)
        self.sync(2, high_score=920000, update_datetime=None)
        self.sync(3, stage_cnt=12, high_score=950000, seconds=WEEK)
        self.ask()
        self.assertEqual(self.count("kind='play'"), 4)
        self.assertEqual(self.count("kind='growth-pb'"), 4)
        self.assertEqual(self.sql('SELECT week,count(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week'),
                         [(ANCHOR, 1), (ANCHOR+WEEK, 1)])
        self.assertEqual(self.count("reward_week IS NULL AND occurred_at IS NULL"), 3)
        self.assertEqual(self.sql("SELECT occurred_at FROM practice_event WHERE kind='growth-pb' AND chart='song:3:course:4'"),
                         [(None,)])
        self.assertEqual(len(self.experiences()), 4)

    def test_effective_boundary_and_no_repricing(self):
        w = self.setup_world(now=ANCHOR-2000)
        self.ask()
        self.sync(1)
        self.ask()
        self.assertEqual(self.count(), 0)
        self.sync(1, seconds=2000, update_datetime=iso(ANCHOR-1))
        self.ask()
        self.assertEqual(self.count(), 0)
        self.sync(1, update_datetime=iso(ANCHOR))
        self.ask()
        self.assertEqual(self.sql("SELECT reward_week,occurred_at FROM practice_event WHERE kind='play'"), [(ANCHOR, ANCHOR)])

    def test_hiroba_uses_bounded_receipts_never_scraper_timestamp(self):
        w = self.setup_world(source='hiroba')
        self.ask()
        self.sync(1, high_score=941111, best_score_rank=5, full_combo_cnt=1, crown='gold')
        self.ask()
        self.assertEqual(self.count(), 4)
        self.assertEqual(self.count("grade='B' AND occurred_at IS NULL AND reward_week IS NOT NULL"), 4)
        self.sync(1, high_score=951111, seconds=WEEK)
        self.ask()
        self.assertEqual(self.count("grade='B' AND occurred_at IS NULL AND reward_week IS NULL"), 2)
        self.assertEqual(self.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
        self.assertEqual(len(self.experiences()), 2)

    def test_all_five_courses_and_conflicting_or_off_shelf_rows(self):
        w = self.setup_world(rows=8)
        for name in ('song_data.json', 'song_data_raw.json'):
            path = w.fx.songs / name
            songs = json.loads(path.read_text())
            for i, row in enumerate(w.rows[:5], 1):
                songs[i - 1]['level_' + str(i)] = 6
                row['level'] = i
            songs[5]['shelf_status'] = 1
            path.write_text(json.dumps(songs))
        w.rows[6]['side'] = 'p1'
        w.rows[7]['_duplicate_chart'] = True
        self.sync()
        self.ask()
        self.sync(*range(1, 9), high_score=845000)
        self.ask()
        self.assertEqual(self.sql("SELECT chart FROM practice_event WHERE kind='play' ORDER BY chart"),
                         [(f'song:{i}:course:{i}',) for i in range(1, 6)])

    def test_catalog_uses_overseas_coverage_and_only_proven_counters(self):
        w = self.setup_world(source='hiroba', rows=4)
        path = w.fx.songs / 'song_data.json'
        songs = json.loads(path.read_text())
        for i, song in enumerate(songs, 1):
            song['arcade_availability'] = dict(overseas=dict(
                source='https://taiko.wiki/api/song', snapshot_sha256='a'*64,
                freshness='cache' if i != 2 else 'unknown', levels={'4': 5}, status='available_candidate'))
        songs[0]['shelf_status'] = 1  # absent CN, available overseas
        path.write_text(json.dumps(songs))
        self.sync()
        self.ask()
        self.sync(1, 2, high_score=850000)
        # Feed without a native per-chart counter proof.
        self.ask()
        self.assertEqual(self.sql("SELECT chart FROM practice_event WHERE kind='play'"), [('song:1:course:4',)])
        w.now += 900
        w.rows[2].update(stage_cnt=9, update_datetime=iso(w.now-10))
        w.fx.publish(dict(songs=w.rows, _meta=dict(source='hiroba', source_account=w.fx.player,
                                                   merge_topology=[], synced_at=iso(w.now - 1))))
        self.ask()
        self.assertEqual(self.count("kind='play'"), 1)

    def test_older_play_rechecks_after_a_new_delivery_moves_the_chart_cursor(self):
        w = self.setup_world(rows=3)
        self.ask()
        w.fx.offer([action(1)])
        w.deliver()
        self.ask()
        self.sync(1, high_score=954000, full_combo_cnt=1, best_score_rank=5)
        self.ask()
        with w.engine.ledger.snapshot() as conn:
            rows = [dict(row) for row in conn.execute(_FACTS + 'e.target_id IS NULL', (w.fx.player,))]
        self.assertEqual({row['kind'] for row in rows}, {'play', 'growth-pb', 'growth-crown', 'growth-flag'})
        old = self.scalar('SELECT baseline FROM practice_observation')
        self.sync(1, high_score=955000)
        w.fx.offer([dict(action(1), actionId='later', target=980000, lifecycle=dict(field='high_score', threshold=980000))])
        w.deliver()
        self.ask()
        self.assertEqual(self.scalar('SELECT baseline FROM practice_observation'), old)
        replacement = self.scalar("SELECT baseline FROM practice_target WHERE status='offered'")
        self.assertEqual(json.loads(replacement)['record']['high_score'], 955000)
        with w.engine.ledger.snapshot() as conn, w.fx.reader.grant(w.fx.actor) as grant:
            for row in rows:
                # New neutral facts retain the real attendance boundary. An
                # old binary had only its own chart cursor and frozen passes.
                moved = dict(row, baseline=replacement, started_at=w.now)
                self.assertIsNotNone(verify(moved, grant=grant, now=w.now))
                detail = json.loads(row['detail'])
                detail.pop('practice_start')
                legacy = dict(moved, detail=json.dumps(detail))
                self.assertIsNone(verify(legacy, grant=grant, now=w.now))
                self.assertIsNotNone(verify(legacy, grant=grant, now=w.now, conn=conn))
                self.assertIsNone(verify(dict(legacy, player='other'), grant=grant, now=w.now, conn=conn))
                self.assertIsNone(verify(dict(legacy, reward_week=ANCHOR-WEEK), grant=grant, now=w.now, conn=conn))

    def test_a_newer_sheet_on_another_platform_cannot_discard_an_earlier_ack(self):
        w = self.setup_world(rows=4)
        a, b = w.fx.actor, 'qq_official:deferred_sheet'
        w.fx.state.records.append((2, b, w.fx.player, 1, 1, w.fx.source, 0))
        self.ask()
        w.fx.actor = b
        self.ask()
        w.fx.actor = a
        w.fx.offer([action(1)])
        w.deliver()
        first = w.now
        # Loss between receipt insertion and sync_sheet_delivery.
        w.fx.actor = b
        self.sync(1, high_score=934000)
        self.ask()
        self.assertFalse(self.sql('SELECT * FROM practice_target'))
        self.assertEqual(self.count("kind='play'"), 1)
        w.fx.offer([action(2)])
        w.deliver()
        self.ask()
        self.sync(2, high_score=954000)
        self.ask()
        self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='score_growth'"), 1)
        w.fx.actor = a
        self.ask()
        self.assertEqual(self.sql("SELECT DISTINCT started_at FROM practice_target "
                                  "WHERE json_extract(spec,'$.chart')='song:1:course:4'"), [(first,)])
        self.assertEqual(self.sql("SELECT reason FROM practice_delivery_sync ORDER BY delivery"),
                         [('synchronized',), ('synchronized',)])
        self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='score_growth'"), 2)
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertEqual(self.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
        before = self.sql('SELECT * FROM reward ORDER BY id')
        for actor in (a, b, a):
            w.fx.actor = actor
            self.ask()
        self.assertEqual(before, self.sql('SELECT * FROM reward ORDER BY id'))

    def test_another_platforms_settlement_does_not_consume_the_original_gold_observation(self):
        w = self.setup_world(rows=3)
        a, b = w.fx.actor, 'qq_official:second_principal'
        w.fx.state.records.append((2, b, w.fx.player, 1, 1, w.fx.source, 0))
        self.ask()
        w.fx.offer([action(1)])
        w.deliver()
        self.ask()
        w.fx.actor = b
        self.ask('makina')
        w.fx.actor = a
        self.sync(1, high_score=910000)
        self.ask()
        self.assertEqual(self.sql("SELECT json_extract(spec,'$.category') FROM practice_event "
                                  "WHERE kind='goal' ORDER BY 1"), [('replay',), ('score_growth',)])
        self.assertEqual(self.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 1)
        self.assertEqual(self.count("kind='gold'"), 0)
        w.fx.actor = b
        self.sync(1, high_score=953000)
        self.ask()
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertEqual(self.count("kind='gold'"), 0)
        self.assertIn('自主练习', self.ask('makina 共同经历'))
        w.fx.actor = a
        self.ask()
        self.assertEqual(self.count("kind='gold'"), 1)
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertEqual(self.count("kind='growth-pb'"), 2)
        self.assertEqual(self.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
        rewards = self.sql('SELECT id,kind,exp,sand,bond FROM reward ORDER BY id')
        for actor in (b, a, b):
            w.fx.actor = actor
            self.ask()
        self.assertEqual(self.sql('SELECT id,kind,exp,sand,bond FROM reward ORDER BY id'), rewards)

    def test_rebinding_and_receipt_preserve_a_disputed_pb_until_a_verified_improvement(self):
        from test_r2b_goals import specialist
        for before in (True, False):
            with self.subTest(settled_before_rebinding=before):
                w = self.setup_world(rows=3)
                self.ask()
                self.sync(1, 2, high_score=866000, highscore_datetime=iso(w.now - 60))
                if before:
                    self.ask()
                w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
                w.fx.offer([specialist(1)])
                w.deliver()
                self.ask()
                self.assertTrue(json.loads(self.scalar(
                    "SELECT baseline FROM practice_target WHERE json_extract(spec,'$.category')='specialist'"
                ))['scoreConflict'])
                self.sync(1, 2, best_score_rank=5)
                self.ask()
                self.assertEqual(self.count("kind LIKE 'growth-%'"), 0)
                self.sync(1, 2, high_score=950000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
                self.ask()
                self.assertEqual(self.count("kind='growth-pb'"), 2)
                self.assertEqual(self.count("kind='growth-flag'"), 2)
                state = self.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%' "
                                    "ORDER BY updated_at DESC LIMIT 1")
                self.assertNotIn('conflicts', json.loads(state))

    def test_delivery_during_removal_or_reset_cannot_bypass_the_account_floor(self):
        from test_r2b_goals import specialist
        for new_binding in (True, False):
            for removed in (True, False):
                with self.subTest(new_binding=new_binding, removed=removed):
                    w = self.setup_world(rows=2)
                    self.ask()
                    saved = deepcopy(w.rows)
                    if removed:
                        w.rows = w.rows[1:]
                    else:
                        w.rows[0].update(stage_cnt=0, high_score=0, best_score_rank=0, clear_cnt=0)
                    self.sync()
                    if new_binding:
                        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
                    w.fx.offer([specialist(1)])
                    w.deliver()
                    self.ask()
                    w.rows = saved
                    self.sync(1, stage_cnt=1, high_score=915000, best_score_rank=5, full_combo_cnt=1)
                    self.ask()
                    self.assertEqual(self.count(), 0)
                    self.assertFalse(self.sql('SELECT * FROM weekly_reward_opportunity'))
                    self.assertFalse(self.sql('SELECT * FROM reward'))

    def test_two_different_targets_on_one_chart_do_not_steal_the_other_bindings_upgrade(self):
        from test_r2b_goals import crown
        w = self.setup_world(rows=3)
        a, b = w.fx.actor, 'qq_official:separate_target'
        w.fx.state.records.append((2, b, w.fx.player, 1, 1, w.fx.source, 0))
        self.ask()
        w.fx.offer([action(1)])
        w.deliver()
        self.ask()
        self.sync(1, high_score=910000)
        self.ask()
        w.fx.actor = b
        self.ask()
        w.fx.offer([dict(crown(1), actionId='other-fc')])
        w.deliver()
        self.ask()
        self.sync(1, high_score=951000, full_combo_cnt=1, best_score_rank=5, crown='gold')
        self.ask()
        self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='crown'"), 1)
        self.assertEqual(self.count("kind='gold' AND json_extract(spec,'$.category')='score_growth'"), 0)
        w.fx.actor = a
        self.ask()
        self.assertEqual(self.count("kind='gold' AND json_extract(spec,'$.category')='score_growth'"), 1)
        self.assertEqual(self.count("kind='play'"), 2)
        self.assertEqual(self.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)

    def test_an_earlier_deferred_exposure_does_not_replace_the_issuing_receipt(self):
        from taiko_bot.makina.chapter_evidence import first_sheet
        for same_second in (True, False):
            with self.subTest(same_second=same_second):
                w = self.setup_world(rows=3)
                a, b = w.fx.actor, 'qq_official:second_sheet'
                w.fx.state.records.append((2, b, w.fx.player, 1, 1, w.fx.source, 0))
                self.ask()
                w.fx.offer([action(1)])
                w.deliver()
                initial = w.now
                w.fx.actor = b
                self.ask()
                # A second, genuine publication before receipt recovery.
                self.sync(seconds=0 if same_second else 300)
                w.fx.offer([dict(action(1), actionId='newer-pb'), action(2)])
                w.deliver()
                self.ask()
                self.sync(1, high_score=953000)
                self.ask()
                original = [item for item in self.experiences() if item.goal_kind]
                self.assertEqual(len(original), 1)
                w.fx.actor = a
                self.ask()
                w.fx.actor = b
                self.ask()
                self.assertEqual([item for item in self.experiences() if item.goal_kind], original)
                self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='score_growth'"), 1)
                with w.engine.ledger.snapshot() as conn:
                    self.assertEqual(first_sheet(conn, w.fx.player), dict(at=initial, goals=1, reached=1))

    def test_training_on_first_fresh_native_play_keeps_both_facts_without_a_discovery_goal(self):
        from test_r2b_goals import specialist
        w = self.setup_world(rows=2)
        row = w.rows.pop()
        self.sync()
        self.ask()
        w.fx.offer([specialist(2)])
        w.deliver()
        self.ask()
        w.rows.append(row)
        self.sync(2, stage_cnt=1, high_score=922000, best_score_rank=5)
        self.ask()
        self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='specialist'"), 1)
        self.assertEqual(self.count("kind='goal' AND json_extract(spec,'$.category')='discovery'"), 0)
        self.assertEqual(self.count("kind='play' AND json_extract(spec,'$.category')='discovery'"), 1)
        self.assertTrue(self.experiences()[0].first_play)

    def test_rebinding_and_manual_source_cannot_reuse_old_grant(self):
        w = self.setup_world()
        self.ask()
        self.sync(1)
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
        self.ask()
        self.assertEqual(self.count(), 0)
        self.sync(1)
        self.ask()
        self.assertEqual(self.count(), 1)
        w = self.setup_world(source='manual')
        self.ask()
        self.sync(1, high_score=950000)
        self.ask()
        self.assertEqual(self.count(), 0)

    def test_disjoint_crowns_do_not_repeat_an_earlier_milestone(self):
        w = self.setup_world(rows=1)
        w.rows[0].update(clear_cnt=0)
        self.sync()
        self.ask()
        self.sync(1, dondaful_combo_cnt=1)
        self.ask()
        self.sync(1, clear_cnt=1)
        self.ask()
        self.sync(1, full_combo_cnt=1)
        self.ask()
        self.assertEqual(self.count("kind='growth-crown'"), 1)
        proof = json.loads(self.scalar("SELECT detail FROM practice_event WHERE kind='growth-crown'"))
        self.assertEqual(proof['crowns'], [1, 2, 3])

    def test_rollback_at_final_fence_keeps_the_anchor_and_replays_once(self):
        w = self.setup_world()
        self.ask()
        before = self.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'")
        self.sync(1)
        with w.fx.reader.grant(w.fx.actor) as grant:
            calls = []
            def fence():
                calls.append(True)
                if len(calls) == 2:
                    raise RuntimeError('synthetic revocation')
                grant.verify()
            with self.assertRaisesRegex(RuntimeError, 'synthetic revocation'):
                w.engine.execute(grant, now=w.now, validate=fence)
        self.assertEqual(self.scalar("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'"), before)
        self.assertEqual(self.count(), 0)
        self.ask()
        self.ask()
        self.assertEqual(self.count(), 1)
