"""Synthetic causal-time, independent budget and persistent-goal acceptance cases."""
import asyncio
import json
import os
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from experience import World, iso
from taiko_bot.makina.engine import GrowthEngine, week_start
from taiko_bot.makina.reward_policy import RewardPolicy
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery

DAY = 86400
WEEK = 7 * DAY


class WeekContinuityTests(unittest.TestCase):
    def world(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        self.w = World(temp.name, **options)
        self.w.engine = GrowthEngine(self.w.path, policy=RewardPolicy())
        self.first_week = week_start(self.w.now)
        return self.w

    def sheet(self):
        w = self.w
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def play(self, *, play_at=None, pool=None):
        self.w.play(play_at=play_at)
        self.w.fx.offer(pool or World.pool())

    def sql(self, query, *args):
        with sqlite3.connect(self.w.path) as db:
            return db.execute(query, args).fetchall()

    def slots(self):
        return self.sql('SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week')

    def test_a_play_in_a_week_the_player_skipped_is_paid_when_they_return(self):
        w = self.world()
        self.sheet()
        w.now += 8 * DAY
        self.play()
        play_week = week_start(w.now)
        w.now += WEEK
        self.assertTrue(self.sheet())
        self.assertEqual(self.slots(), [(play_week, 9)])
        self.assertEqual(self.sql('SELECT DISTINCT week FROM reward'), [(play_week,)])
        self.assertNotEqual(play_week, week_start(w.now))

    def test_generated_but_unsent_sheet_never_creates_a_target_or_baseline(self):
        self.world(delivered=False)
        self.sheet()
        self.play()
        self.sheet()
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_target'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_observation'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])

    def test_legacy_offered_but_never_delivered_goal_is_not_adopted(self):
        from legacy_fixture import seed_started_goal
        w = self.world(delivered=False)
        seed_started_goal(w, 'offered')
        self.sheet()
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_target'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_observation'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM mission'), [(1,)])

    def test_explicitly_accepted_legacy_goal_preserves_original_spec_and_baseline(self):
        from legacy_fixture import seed_started_goal
        from taiko_bot.makina.ledger import encode
        w = self.world(delivered=False)
        spec, baseline = seed_started_goal(w, 'accepted')
        self.sheet()
        self.assertEqual(self.sql('SELECT spec,baseline,started_at FROM practice_target'),
                         [(encode(spec), encode(baseline), w.now)])

    def test_legacy_offered_goal_starts_no_earlier_than_its_actual_delivery(self):
        from legacy_fixture import seed_started_goal
        w = self.world(delivered=False)
        spec, baseline = seed_started_goal(w, 'offered')
        sent_at = w.now+10
        w.fx.store.deliver(spec['action']['batchId'], [spec['action']['actionId']], timestamp=iso(sent_at))
        w.now += 20
        self.sheet()
        self.assertEqual(self.sql('SELECT started_at FROM practice_target'), [(sent_at,)])

    def test_acknowledged_receipt_recovers_after_sync_interruption(self):
        w = self.world()
        # Receipt is durable; no Makina transaction has happened yet.
        self.play()
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 9)])
        targets = self.sql('SELECT id,spec,started_at,baseline FROM practice_target ORDER BY id')
        rewards = self.sql('SELECT * FROM reward ORDER BY id')
        self.sheet()
        self.assertEqual(self.sql('SELECT id,spec,started_at,baseline FROM practice_target ORDER BY id'), targets)
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), rewards)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_delivery_sync'), [(1,)])

    def test_goal_spec_and_baseline_are_frozen_across_multiple_delivered_batches(self):
        w = self.world()
        self.sheet()
        before = self.sql('SELECT id,spec,started_at,baseline FROM practice_target ORDER BY id')
        for _ in range(3):
            w.now += 100
            w.publish(w.now-5)
            w.fx.offer(World.pool())
            w.deliver()
            self.sheet()
        self.assertEqual(self.sql('SELECT id,spec,started_at,baseline FROM practice_target ORDER BY id'), before)
        self.assertGreater(self.sql('SELECT COUNT(*) FROM practice_target_exposure')[0][0], len(before))
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])

    def test_delayed_new_goal_replays_its_baseline_without_rewinding_existing_chart(self):
        w = self.world()
        self.sheet()
        w.now += 120
        w.publish(w.now-5)
        extra = dict(World.pool()[0], actionId='higher-pb', target=960000,
                     lifecycle=dict(field='high_score', threshold=960000), goal='达到 960,000 分')
        w.fx.offer([extra])
        w.deliver()
        self.play()
        # Another existing observation can advance before recovery of this receipt.
        with patch('taiko_bot.makina.growth_sync.recover', return_value=set()):
            self.sheet()
        before = self.sql('SELECT * FROM reward ORDER BY id')
        cursor = self.sql('SELECT * FROM practice_observation ORDER BY chart')
        self.sheet()
        self.assertEqual(self.sql("SELECT status FROM practice_target WHERE json_extract(spec,'$.goal')='达到 960,000 分'"),
                         [('completed',)])
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)
        self.assertEqual(self.sql('SELECT * FROM practice_observation ORDER BY chart'), cursor)

    def test_last_weeks_single_play_reported_on_monday_stays_last_week(self):
        w = self.world()
        self.sheet()
        w.now = self.first_week + WEEK + 36000
        self.sheet()  # opening the Bot on Monday does not renew any target
        self.play(play_at=self.first_week + WEEK - 3600)
        self.assertTrue(self.sheet())
        self.assertEqual(self.slots(), [(self.first_week, 9)])
        self.assertEqual(self.sql('SELECT DISTINCT reward_week FROM practice_event'), [(self.first_week,)])
        before = self.sql('SELECT * FROM reward')
        w.now += DAY
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward WHERE bond=0'), [r for r in before if not r[11]])
        self.assertEqual(self.sql('SELECT SUM(bond) FROM reward'), [(4,)])

    def test_goal_identity_start_and_baseline_survive_mondays(self):
        w = self.world()
        self.sheet()
        before = self.sql('SELECT id,status,started_at,baseline FROM practice_target ORDER BY id')
        self.assertGreater(len(before), 12)  # reward budget is independent of number of real goals
        w.now += 4 * WEEK
        self.assertFalse(self.sheet())
        self.assertEqual(self.sql('SELECT id,status,started_at,baseline FROM practice_target ORDER BY id'), before)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM mission'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])

    def test_a_goal_pinned_earlier_keeps_its_status_and_baseline_across_weeks(self):
        w = self.world()
        self.sheet()
        number, baseline = self.sql('SELECT id,baseline FROM practice_target LIMIT 1')[0]
        self.sql("UPDATE practice_target SET status='accepted' WHERE id=?", number)
        w.now += WEEK
        self.sheet()
        self.assertEqual(self.sql('SELECT status,baseline FROM practice_target WHERE id=?', number), [('accepted', baseline)])

    def test_same_chart_many_goals_and_replays_cost_one_slot_per_week(self):
        w = self.world()
        self.sheet()
        self.play()
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 9)])
        self.assertGreater(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='goal'")[0][0], 9)
        before = self.sql('SELECT * FROM reward')
        self.play()
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward'), before)
        w.now += WEEK
        self.play()
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 9), (week_start(w.now), 9)])

    def test_new_week_without_new_play_has_no_slot(self):
        w = self.world()
        self.sheet()
        self.play()
        self.sheet()
        w.now += WEEK
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 9)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM weekly_reward_budget'), [(2,)])

    def test_cross_week_multi_play_never_dates_a_pb_or_crown_by_last_play(self):
        w = self.world()
        self.sheet()
        # A post-target snapshot proves the PB and FC were still absent on Sunday.
        w.now = self.first_week + WEEK - 7200
        w.publish(w.now - 5)
        self.sheet()
        # Sunday PB/FC, Monday replay, Tuesday sync: only Monday's ordinary play is dated.
        monday_play = self.first_week + WEEK + 3600
        w.now = monday_play + DAY
        for row in w.rows:
            row.update(stage_cnt=row['stage_cnt'] + 2, high_score=970000, best_score_rank=5,
                       clear_cnt=row['clear_cnt'] + 2, full_combo_cnt=row['full_combo_cnt'] + 1,
                       update_datetime=iso(monday_play - 20))
        w.publish(w.now - 5)
        w.fx.offer(World.pool())
        self.sheet()
        goals = self.sql("SELECT occurred_at,reward_week,grade FROM practice_event WHERE kind='goal' "
                         "AND json_extract(spec,'$.behavior_category') IN ('score_growth','crown')")
        self.assertTrue(goals)
        self.assertTrue(all(row == (None, None, 'B') for row in goals), goals)
        plays = self.sql("SELECT DISTINCT occurred_at,reward_week FROM practice_event WHERE kind='play'")
        self.assertEqual(plays, [(monday_play-20, week_start(monday_play))])
        # A factual accomplishment survives even when the economy cannot assign its interval.
        self.assertGreater(self.sql("SELECT COUNT(*) FROM practice_target WHERE status='completed'")[0][0], 0)

    def test_two_plays_inside_one_week_certify_interval_not_fake_achievement_time(self):
        w = self.world()
        self.sheet()
        w.now += 1000
        w.publish(w.now - 5)
        self.sheet()
        w.now += 1000
        for row in w.rows:
            row.update(stage_cnt=row['stage_cnt']+2, high_score=970000, best_score_rank=5,
                       clear_cnt=row['clear_cnt']+2, full_combo_cnt=row['full_combo_cnt']+1,
                       update_datetime=iso(w.now-20))
        w.publish(w.now-5)
        w.fx.offer(World.pool())
        self.sheet()
        goals = self.sql("SELECT occurred_at,reward_week,grade FROM practice_event WHERE kind='goal' "
                         "AND json_extract(spec,'$.behavior_category') IN ('score_growth','crown')")
        self.assertTrue(goals)
        self.assertTrue(all(row == (None, self.first_week, 'B') for row in goals), goals)

    def test_twelve_slots_reach_fixed_caps_but_overflow_keeps_history(self):
        w = self.world(spare=True)
        self.sheet()
        self.play(pool=World.pool(spare=True))
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 12)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM weekly_reward_opportunity WHERE slot IS NULL'), [(2,)])
        self.assertEqual(self.sql('SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward'), [(100, 100, 80)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='play'"), [(14,)])
        with w.fx.reader.grant(w.fx.actor) as grant:
            result = w.engine.execute(grant, now=w.now, validate=grant.verify)
        self.assertGreaterEqual(result['achievement_counts']['practice'], 14)
        self.assertTrue(result['memories'])
        before = self.sql('SELECT * FROM reward')
        self.play(pool=World.pool(spare=True))
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward'), before)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='play'"), [(28,)])

    def test_rotation_preferences_and_repeated_sync_do_not_reset_the_budget(self):
        w = self.world(spare=True)
        self.sheet()
        self.play(pool=World.pool(spare=True))
        self.sheet()
        before = self.sql('SELECT * FROM weekly_reward_opportunity ORDER BY chart')
        asyncio.run(w.command('真希奈 方向 PB'))
        w.fx.offer(World.pool())
        self.sheet()
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM weekly_reward_opportunity ORDER BY chart'), before)

    def test_intermediate_publications_recover_each_real_play_once(self):
        w = self.world()
        self.sheet()
        self.play()
        self.play()
        # Receipt history normally recovers the intermediate play, including its original week.
        self.sheet()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='play'"), [(18,)])
        self.assertEqual(self.slots(), [(self.first_week, 9)])

    def test_browsing_new_scores_defers_economy_and_hot_pages_take_no_write_lock(self):
        w = self.world()
        self.sheet()
        self.play()
        with patch.object(w.engine.ledger, 'transaction', side_effect=AssertionError('view took a write lock')):
            for page in ('商店', '背包', '成就详情'):
                with w.fx.reader.grant(w.fx.actor) as grant:
                    state = w.engine.execute(grant, now=w.now, validate=grant.verify, page_name=page)
                self.assertEqual(state['settled'], 0)
                self.assertEqual(state['missions'], [])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.assertTrue(self.sheet())
        before = self.sql('SELECT * FROM reward ORDER BY id')
        with patch.object(w.engine.ledger, 'transaction', side_effect=AssertionError('hot view took a write lock')):
            self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)

    def test_first_sheet_ack_starts_goals_without_settling_or_rewriting_first_observation(self):
        w = self.world()
        sync_sheet_delivery(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
        baseline = json.loads(self.sql('SELECT snapshot FROM practice_first_grant')[0][0])
        self.assertGreater(self.sql('SELECT COUNT(*) FROM practice_target')[0][0], 0)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM weekly_reward_budget'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.play()
        self.assertTrue(self.sheet())
        kind, raw = self.sql('SELECT baseline_kind,baseline FROM legacy_profile')[0]
        self.assertEqual(kind, 'first_makina_observation')
        self.assertEqual(json.loads(raw), baseline)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_first_grant'), [(0,)])

    def test_restored_archive_backfills_old_week_without_double_spending(self):
        w = self.world()
        self.sheet()
        self.play()
        commit = w.fx.publication['commitId']
        archive = w.fx.userdata / '.taiko-publications' / w.fx.player / 'commits' / (commit + '.json')
        self.play()
        raw = archive.read_bytes()
        archive.unlink()
        self.assertTrue(self.sheet())  # durable endpoints already prove the latest play
        before = self.sql('SELECT * FROM reward ORDER BY id')
        self.assertGreater(self.sql('SELECT COUNT(*) FROM practice_evidence_gap')[0][0], 0)
        with patch.object(w.engine.ledger, 'transaction', side_effect=AssertionError('unchanged archive retried')):
            self.assertTrue(self.sheet())
        archive.write_bytes(raw)
        self.assertTrue(self.sheet())
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_evidence_gap'), [(0,)])
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)
        self.assertEqual(self.slots(), [(self.first_week, 9)])

    def test_budget_and_events_are_immutable(self):
        self.world()
        self.sheet()
        self.play()
        self.sheet()
        for table in ('weekly_reward_budget', 'weekly_reward_opportunity', 'practice_event'):
            for operation in ('DELETE FROM', 'UPDATE'):
                with self.subTest(table=table, operation=operation), sqlite3.connect(self.w.path) as conn:
                    with self.assertRaisesRegex(sqlite3.IntegrityError, 'immutable'):
                        conn.execute(f'{operation} {table}' + (' SET player=player' if operation == 'UPDATE' else ''))

    def test_final_grant_validation_rolls_back_all_settlement(self):
        w = self.world()
        self.sheet()
        self.play()
        before = self.sql('SELECT COUNT(*) FROM practice_event')
        with w.fx.reader.grant(w.fx.actor) as grant:
            checks = []
            def validate():
                checks.append(True)
                if len(checks) > 1:
                    raise ValueError('revoked during settlement')
            with self.assertRaisesRegex(ValueError, 'revoked'):
                w.engine.execute(grant, now=w.now, validate=validate)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_event'), before)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.assertTrue(self.sheet())

    def test_concurrent_settlement_has_one_chart_week_claim(self):
        self.world()
        self.sheet()
        self.play()
        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(lambda _: self.sheet(), range(2)))
        self.assertEqual(self.slots(), [(self.first_week, 9)])
        self.assertEqual(self.sql('SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward'), [(75, 45, 35)])

    def test_legacy_rewards_and_assets_are_not_rewritten_or_double_paid(self):
        from legacy_fixture import seed_paid_week
        w = self.world(delivered=False)
        seed_paid_week(w, tiers=5)
        before = self.sql('SELECT * FROM reward ORDER BY id')
        profile = self.sql('SELECT exp,sand,bond FROM profile')
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)
        self.assertEqual(self.sql('SELECT exp,sand,bond FROM profile'), profile)
        self.play()
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id LIMIT ?', len(before)), before)
        self.assertEqual(self.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(100, 80)])

    def test_recovered_history_distributes_sunday_and_monday_to_separate_weeks(self):
        w = self.world()
        self.sheet()
        w.now = self.first_week + WEEK - 3600
        self.play()
        w.now = self.first_week + WEEK + 3600
        self.play()
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 9), (self.first_week+WEEK, 9)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='play'"), [(18,)])
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 9), (self.first_week+WEEK, 9)])

    def test_unavailable_history_chain_recovers_durable_endpoints_once(self):
        from taiko_bot.makina.native import NativeGrant
        self.world()
        self.sheet()
        self.play()
        self.play()
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.assertTrue(self.sheet())
        self.assertGreater(self.sql("SELECT COUNT(*) FROM practice_target WHERE status='completed'")[0][0], 0)
        before = self.sql('SELECT * FROM reward ORDER BY id')
        self.play()
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)

    def test_default_engine_is_continuous_even_with_a_retired_model_env(self):
        w = self.world()
        with patch.dict(os.environ, {'TAIKO_MAKINA_MODEL': 'weekly'}):
            w.engine = GrowthEngine(w.path)
            self.sheet()
        self.assertEqual(self.sql('SELECT COUNT(*) FROM mission'), [(0,)])
        self.assertGreater(self.sql('SELECT COUNT(*) FROM practice_target')[0][0], 12)

    def test_budget_snapshot_is_not_changed_by_a_new_candidate_parameter(self):
        w = self.world()
        self.sheet()
        w.engine = GrowthEngine(w.path, policy=RewardPolicy(opportunities=10))
        self.play()
        self.sheet()
        self.assertEqual(self.sql("SELECT json_extract(policy,'$.opportunities') FROM weekly_reward_budget"), [(12,)])
        self.assertEqual(self.sql('SELECT SUM(raw) FROM reward'), [(75,)])

    def test_actual_time_not_a_future_or_unchanged_clock_is_required(self):
        w = self.world()
        self.sheet()
        self.play(play_at=w.now+DAY)
        self.assertFalse(self.sheet())
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])

    def test_candidate_interface_has_persistent_targets_and_separate_budget(self):
        w = self.world()
        text = asyncio.run(w.command('真希奈 任务'))
        self.assertIn('持续练习', text)
        self.assertNotIn('本周奖励机会', text)
        self.assertNotIn('本周练习', text)
        self.assertNotRegex(text, '练习 [0-9]')
        self.assertNotIn('积累 1 点', text)
        self.assertNotIn('替换次数', text)
        number = self.sql('SELECT id FROM practice_target LIMIT 1')[0][0]
        # The old detail command opens the same list; only the first view carries the one-time note.
        again = asyncio.run(w.command(f'真希奈 详情 {number}'))
        self.assertIn('持续练习 · 当前推荐', again)
        self.assertTrue(text.startswith(again))

    def test_real_growth_and_crown_after_the_cap_are_recorded_without_more_economy(self):
        w = self.world(spare=True)
        self.sheet()
        self.play(pool=World.pool(spare=True))
        self.sheet()
        before = self.sql('SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward')
        w.now += 1000
        for row in w.rows:
            row.update(stage_cnt=row['stage_cnt']+1, high_score=980000,
                       dondaful_combo_cnt=row['dondaful_combo_cnt']+1, update_datetime=iso(w.now-20))
        w.publish(w.now-5)
        w.fx.offer(World.pool(spare=True))
        self.sheet()
        self.assertEqual(self.sql('SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward'), before)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='growth-pb'"), [(27,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='growth-crown'"), [(28,)])
        with w.fx.reader.grant(w.fx.actor) as grant:
            result = w.engine.execute(grant, now=w.now, validate=grant.verify)
        self.assertEqual(result['achievement_counts']['df'], 14)
        self.assertGreater(result['achievement_counts']['commission'], 0)
        self.assertTrue(any(m['kind'] == 'df' for m in result['memories']))

    def test_auditor_can_recompute_a_claim_after_the_live_cursor_advances(self):
        self.world()
        self.sheet()
        self.play()
        self.sheet()
        raw, week = self.sql("SELECT detail,reward_week FROM practice_event WHERE kind='play' LIMIT 1")[0]
        detail = json.loads(raw)
        old, new = detail['previous_observation'], detail['current_observation']
        self.assertEqual(new['record']['stage_cnt']-old['record']['stage_cnt'], detail['delta'])
        self.assertEqual(detail['attribution'], 'trusted_play_clock')
        self.assertEqual(week_start(detail['occurred_at']), week)
        self.play()
        self.sheet()
        self.assertEqual(self.sql("SELECT detail FROM practice_event WHERE kind='play' ORDER BY id LIMIT 1"), [(raw,)])

    def test_monday_refreshes_allowance_without_renewing_any_goal(self):
        w = self.world()
        self.sheet()
        self.play()
        self.sheet()
        before = self.sql('SELECT id,started_at FROM practice_target ORDER BY id')
        w.now = self.first_week+WEEK
        with w.fx.reader.grant(w.fx.actor) as grant:
            result = w.engine.execute(grant, now=w.now, validate=grant.verify)
        self.assertEqual((result['opportunities_used'], result['opportunities_limit']), (0, 12))
        self.assertEqual(result['cycle']['normalized_growth'], 0)
        self.assertEqual(self.sql('SELECT id,started_at FROM practice_target ORDER BY id'), before)

    def test_candidate_cards_render_only_the_display_copy(self):
        from io import BytesIO
        from PIL import Image
        from taiko_bot.makina.qq import parse
        from taiko_bot.makina.service import _prepare
        from taiko_bot.makina.presentation.image import available_font, render_text_image
        w = self.world()
        for command in ('真希奈 任务', '真希奈 周计划', '真希奈 历史练习'):
            with w.fx.reader.grant(w.fx.actor) as grant:
                reply = _prepare(w.engine, grant, parse(command), w.now).reply
            self.assertNotIn('本周练习', reply.card.transcript())
            png = render_text_image(reply, available_font('/unused')).getvalue()
            with Image.open(BytesIO(png)) as picture:
                self.assertEqual(picture.width, 1040)
                self.assertLess(picture.height, 6000)
            from pathlib import Path
            (Path(os.environ['QA_EVIDENCE_DIR']) / ('continuous-'+parse(command).page_name+'.png')).write_bytes(png)

    def test_adoption_does_not_pay_legacy_quality_gated_rewards_on_a_query(self):
        from legacy_fixture import seed_paid_week
        w = self.world(delivered=False)
        seed_paid_week(w, tiers=0)
        before = self.sql('SELECT * FROM reward ORDER BY id')
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)

    def test_week_is_shanghai_monday_midnight(self):
        from datetime import datetime
        monday = int(datetime.fromisoformat('2026-12-07T00:00:00+08:00').timestamp())
        self.assertEqual(week_start(monday), monday)
        self.assertEqual(week_start(monday-1), monday-WEEK)

    def test_hiroba_cross_week_capture_has_no_new_week_reward(self):
        w = self.world(source='hiroba')
        self.sheet()
        w.now = self.first_week + WEEK - 60
        w.publish(w.now - 5)
        self.sheet()  # establish a fresh chart capture after the goal began
        w.now = self.first_week + WEEK + 60
        self.play()
        self.sheet()
        plays = self.sql("SELECT occurred_at,reward_week FROM practice_event WHERE kind='play'")
        self.assertTrue(plays)
        self.assertTrue(all(row == (None, None) for row in plays), plays)
        self.assertEqual(self.slots(), [])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.sheet()
        self.assertEqual(self.slots(), [])

    def test_a_new_hiroba_training_goal_cannot_borrow_an_older_chart_window(self):
        w = self.world(source='hiroba')
        self.sheet()
        w.now += 1000
        w.publish(w.now-5)
        extra = dict(World.pool()[4], actionId='new-training', family='song:2', chart_id='song:2:course:4')
        pool = [extra]  # keep the new training action inside the displayed specialist quota
        w.fx.offer(pool)
        w.deliver()
        self.sheet()
        number = self.sql("SELECT id FROM practice_target WHERE json_extract(spec,'$.chart')='song:2:course:4' "
                          "AND json_extract(spec,'$.behavior_category')='specialist'")[0][0]
        self.play(pool=pool)
        self.sheet()
        self.assertEqual(self.sql('SELECT status FROM practice_target WHERE id=?', number), [('offered',)])
        self.assertEqual(self.sql("SELECT json_extract(spec,'$.behavior_category') FROM practice_event "
                                 "WHERE chart='song:2:course:4' AND kind='play'"), [('replay',)])
        self.play(pool=pool)
        self.sheet()
        self.assertEqual(self.sql('SELECT status FROM practice_target WHERE id=?', number), [('completed',)])

    def test_hiroba_same_week_fresh_interval_is_paid_once(self):
        w = self.world(source='hiroba')
        self.sheet()
        w.now += 1000
        w.publish(w.now - 5)
        self.sheet()
        self.play()
        self.sheet()
        self.assertEqual(self.slots(), [(self.first_week, 8)])
        self.assertEqual(self.sql("SELECT DISTINCT grade,occurred_at FROM practice_event WHERE kind='play'"), [('B', None)])


if __name__ == '__main__':
    unittest.main()
