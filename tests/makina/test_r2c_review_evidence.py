"""Period boundaries with the actual publication, reward and correspondence paths."""
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_r2c_practice
from experience_r2c_capture import Pictures
from experience_r2c_world import DAY, Studio
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.release_calendar import ANCHOR, SEASON
from taiko_bot.makina.reward_weeks import SHANGHAI


def _stamp(iso):
    return int(datetime.fromisoformat(iso).replace(tzinfo=SHANGHAI).timestamp())


class Periods(unittest.TestCase):
    def self_chosen(self, start=ANCHOR + 600):
        probe = test_r2c_practice.Practice()
        self.addCleanup(probe.doCleanups)
        probe.setup_world(now=start)
        probe.ask('makina')
        return probe

    def studio(self):
        directory = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(directory.cleanup)
        room = Studio(directory.name, '合成鼓手')
        asyncio.run(room.say('makina'))
        return room

    def test_one_keepsake_for_three_confirmed_records_makes_no_claim_of_three_attachments(self):
        probe = self.self_chosen()
        for delay in (300, DAY, DAY):
            probe.sync(1, seconds=delay)
            probe.ask()
        probe.w.now = ANCHOR + 365 * DAY
        text = probe.ask('makina 周年')
        self.assertIn('这一年留下了 3 条练习记录。', text)
        self.assertNotIn('都附在信里', text)
        self.assertEqual(text.count('自主练习'), 1)

    def test_partial_months_at_each_end_have_distinct_years_in_the_picture_and_text(self):
        room = self.studio()
        for day in (0, 364):
            if day:
                room.day(day)
            room.play((1, 2))
            asyncio.run(room.say('makina 结算'))
        room.day(365)
        reply = asyncio.run(room.say('makina 周年'))
        self.assertIn('2026年12月 2 条、2027年12月 2 条', reply.text)
        beats = reply.screen.feature.beats
        self.assertEqual(len(beats), 13)
        self.assertEqual([(v.year, v.label) for v in beats if v.size], [(2026, '12月'), (2027, '12月')])
        path = Path(os.environ['QA_EVIDENCE_DIR']) / 'r2c-year'
        self.assertEqual(Pictures(path)(reply, 'same-month')['width'], 1040)

    def test_empty_final_month_does_not_lose_its_year_on_the_picture(self):
        room = self.studio()
        room.play((1, 2, 3, 4))
        asyncio.run(room.say('makina 结算'))
        room.day(365)
        reply = asyncio.run(room.say('makina 周年'))
        self.assertIn('2026年12月 4 条、2027年12月 0 条', reply.text)
        self.assertEqual(len(reply.screen.feature.beats), 13)
        path = Path(os.environ['QA_EVIDENCE_DIR']) / 'r2c-year-blank'
        printed, render = [], Canvas.render

        def capture(canvas, *args, **kwargs):
            printed.extend(canvas.strings)
            return render(canvas, *args, **kwargs)
        with patch.object(Canvas, 'render', capture):
            self.assertEqual(Pictures(path)(reply, 'empty-final-month')['width'], 1040)
        self.assertIn('2027', printed)
        self.assertIn('2026', printed)

    def test_an_earlier_delivery_is_not_called_a_visit_on_the_anniversary(self):
        directory = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(directory.cleanup)
        room = Studio(directory.name, '合成鼓手')
        room.sheet()
        room.day(5)
        asyncio.run(room.say('makina'))
        room.day(365)
        home = asyncio.run(room.say('makina')).text
        self.assertIn('从最早的记录算起，今天满 1 周年', home)
        self.assertNotIn('最早一次访问', home)
        self.assertIn('第一份推荐', asyncio.run(room.say('makina 周年')).text)
        room.day(370)
        self.assertNotIn('1 周年', asyncio.run(room.say('makina')).text)

    def test_overlapping_play_intervals_do_not_assign_a_first_song(self):
        probe = self.self_chosen()
        probe.sync(1, 2, stage_cnt=10, update_datetime=None)
        probe.ask()
        self.assertEqual(probe.count("kind='play'"), 2)
        self.assertNotIn('合成曲', probe.ask('makina 周年'))
        probe.w.now = ANCHOR + 365 * DAY
        self.assertIn('留下了 2 条练习记录', probe.ask('makina 周年'))
        self.assertIsNone(json.loads(probe.scalar("SELECT payload FROM makina_review WHERE kind='year'"))['first'])

    def test_empty_album_visits_count_as_page_opens_in_four_calendar_weeks_and_can_be_hidden(self):
        probe = self.self_chosen()
        for index in range(5):
            probe.w.now = ANCHOR + index * 7 * DAY + (1800 if not index else 600)
            probe.ask('makina 共同经历')
        self.assertEqual(probe.count(), 0)
        known = probe.ask('makina 习惯提示')
        self.assertIn('最近四周有 4 天打开过回忆类页面', known)
        self.assertIn('4 次页面打开记录', known)
        self.assertNotIn('翻看过以前的记录', known)
        self.assertIn('打开过回忆类页面', probe.ask('makina 季度'))
        self.assertIn('习惯提示已关闭', probe.ask('makina 习惯提示 关'))
        for place in ('习惯提示', '季度', '成长对照'):
            self.assertNotIn('打开过回忆类页面', probe.ask('makina ' + place))
        self.assertIn('最近四周有 4 天打开过回忆类页面', probe.ask('makina 习惯提示 开'))

    def test_a_few_plays_in_week_five_do_not_make_it_the_first_week(self):
        probe = self.self_chosen()
        probe.sync(1)
        self.assertIn('刚刚开头', probe.ask('makina 季度'))
        probe.w.now += 28 * DAY
        current = probe.ask('makina 季度')
        self.assertIn('进行中 · 第 5 周', current)
        self.assertNotIn('刚刚开头', current)
        self.assertIn('短短几拍', current)

    def test_visits_do_not_enter_share_previews_or_confirmed_cards(self):
        room = self.studio()
        room.play((1, 2, 3, 4))
        asyncio.run(room.say('makina 结算'))
        for day in (360, 362, 364):
            room.day(day)
            asyncio.run(room.say('makina 共同经历'))
        room.day(365)
        self.assertIn('3 天打开过回忆类页面', asyncio.run(room.say('makina 习惯提示')).text)
        self.assertIn('第一次翻开这里', asyncio.run(room.say('makina 周年')).text)
        draw = Pictures(Path(os.environ['QA_EVIDENCE_DIR']) / 'r2c-private-visits')
        private = ('合成鼓手', '第一次翻开这里', '回忆类页面', '页面打开记录', '最近的节奏')
        for kind in ('季度 1', '周年'):
            for cmd in ('分享 ' + kind, '确认分享'):
                reply = asyncio.run(room.say('makina ' + cmd))
                self.assertIn('2026.12.28', reply.text)
                for secret in private:
                    self.assertNotIn(secret, reply.text)
                self.assertEqual(draw(reply, kind + cmd, private)['width'], 1040)

    def test_first_sheet_is_one_delivery_even_at_the_same_second_and_stops_at_the_anniversary(self):
        room = self.studio()
        pool = room.pool
        room.pool = lambda: pool()[:2]
        room.sheet()
        room.pool = lambda: pool()[2:]
        room.publish(room.now - 5)
        room.now -= 30  # Studio.sheet advances by 30 s before sending.
        room.sheet()
        with room.engine.ledger.snapshot() as conn:
            self.assertEqual(tuple(conn.execute('SELECT COUNT(DISTINCT at),COUNT(DISTINCT delivery) '
                                                'FROM practice_target_exposure').fetchone()), (1, 2))
        self.assertIn('送达，2 项目标', asyncio.run(room.say('makina 成长对照')).text)
        room.play((2,), 900_000)
        self.assertIn('目标达成', asyncio.run(room.say('makina 结算')).text)
        room.day(366)
        room.play((10,), 900_000)
        self.assertIn('目标达成', asyncio.run(room.say('makina 结算')).text)
        text = asyncio.run(room.say('makina 周年')).text
        self.assertIn('第一份推荐里有 2 项目标，这一年达成了其中 1 项。', text)
        self.assertNotIn('2027.12.29', text)
        self.assertNotIn('之间没有新的练习记录', text)

    def test_quarter_counts_dated_play_without_claiming_cross_boundary_pb_or_crown(self):
        probe = self.self_chosen(ANCHOR + SEASON - 3600)
        probe.sync(1, seconds=5 * 3600, stage_cnt=10, high_score=940_000, best_score_rank=5, full_combo_cnt=2)
        self.assertIn('获得全连皇冠', probe.ask())
        self.assertEqual(probe.sql('SELECT kind,reward_week FROM practice_event ORDER BY kind'),
                         [('growth-crown', None), ('growth-flag', None), ('growth-pb', None), ('play', ANCHOR + SEASON)])
        for offset, cmd in ((0, 'makina 季度'), (SEASON, 'makina 季度 2'), (0, 'makina 分享 季度 2')):
            probe.w.now += offset
            text = probe.ask(cmd)
            self.assertIn('练习记录 1 条', text)
            self.assertNotIn('全连', text)
            self.assertNotIn('940,000', text)
            self.assertNotIn('未计入周奖励', text)
        saved = json.loads(probe.scalar("SELECT payload FROM makina_review WHERE kind='season' AND start_at=?",
                                        ANCHOR + SEASON))
        self.assertEqual(saved['moments'][0]['event_ids'], [probe.scalar("SELECT id FROM practice_event WHERE kind='play'")])
        self.assertIn('获得全连皇冠', probe.ask('makina 共同经历'))

    def test_gold_upgrade_is_not_a_second_goal_in_the_later_year(self):
        room = self.studio()
        room.sheet()
        room.play((2,), 900_000)
        asyncio.run(room.say('makina 结算'))
        room.day(366)
        room.play((2,), 945_000)
        asyncio.run(room.say('makina 结算'))
        room.day(732)
        second = asyncio.run(room.say('makina 周年')).text
        first = asyncio.run(room.say('makina 周年 1')).text
        self.assertIn('拿到金合格 1 项', second)
        self.assertNotIn('达成推荐目标', second)
        self.assertIn('达成推荐目标 1 项', first)
        self.assertNotIn('拿到金合格', first)

    def test_same_evidence_cannot_become_a_weekly_or_monthly_breakthrough(self):
        probe = self.self_chosen(_stamp('2027-02-28 23:00'))
        probe.sync(1, seconds=5 * 3600, stage_cnt=10, high_score=940_000, best_score_rank=5, full_combo_cnt=2)
        probe.ask()
        february = probe.ask('makina 月报')
        self.assertIn('没有算进来', february)
        for day, cmd in (('2027-03-08', 'makina 回信'), ('2027-04-01', 'makina 月报')):
            probe.w.now = _stamp(day)
            text = probe.ask(cmd)
            self.assertIn('自主练习', text)
            self.assertNotIn('全连', text)
            self.assertNotIn('940,000', text)

    def test_known_year_and_unprovable_month_without_a_last_play_clock(self):
        probe = self.self_chosen(_stamp('2027-02-28 23:00'))
        probe.sync(1, 2, 3, 4, seconds=5 * 3600, stage_cnt=10, update_datetime=None)
        probe.ask()
        self.assertEqual(probe.count("kind='play' AND reward_week IS NULL"), 4)
        probe.w.now = _stamp('2028-02-28')
        text = probe.ask('makina 周年')
        self.assertIn('4 条记录还不能确定月份', text)
        self.assertNotIn('每月的鼓点', text)

    def test_leap_day_start_waits_until_shanghai_march_first(self):
        probe = self.self_chosen(_stamp('2028-02-29 19:30'))
        probe.sync(1, 2, 3, 4)
        probe.ask()
        probe.w.now = _stamp('2029-02-28 23:59:59')
        self.assertIn('第一封周年信会写在 2029.03.01', probe.ask('makina 周年'))
        self.assertEqual(probe.scalar('SELECT next_grace FROM practice_sync_cursor'), probe.w.now + 1)
        self.assertNotIn('2 月月报', probe.ask('makina 月报').splitlines()[0])
        probe.w.now += 1
        self.assertIn('距最早一次访问记录 1 周年', probe.ask('makina'))
        self.assertNotIn('距最早一次访问记录', probe.ask('makina'))
        letter = probe.ask('makina 周年')
        self.assertIn('2028.02.29 至 2029.02.28', letter)
        self.assertIn('2028年2月 4 条', letter)
        self.assertEqual(probe.scalar("SELECT COUNT(*) FROM makina_review WHERE kind='year'"), 1)
        self.assertEqual(probe.ask('makina 月报').splitlines()[0], '2 月月报')
        self.assertEqual(probe.scalar("SELECT COUNT(*) FROM makina_review WHERE kind='month' AND end_at=?",
                                      probe.w.now), 1)


class PublicationChanges(unittest.TestCase):
    def opened(self, source='wahlap'):
        probe = test_r2c_practice.Practice()
        self.addCleanup(probe.doCleanups)
        probe.setup_world(source=source, rows=3)
        probe.ask('makina')
        return probe

    def test_catalog_alone_neither_creates_a_play_nor_recovers_an_ineligible_one(self):
        probe = self.opened()
        w = probe.w
        w.fx.set_offered(1, False)
        probe.ask()
        probe.sync(1, high_score=845_000)
        probe.ask()
        w.fx.set_offered(1, True)
        probe.ask()
        self.assertEqual(probe.count(), 0)
        probe.sync(1, high_score=859_000)
        text = probe.ask()
        self.assertIn('845,000 → 859,000', text)
        self.assertEqual(probe.count("kind='play'"), 1)
        self.assertEqual(probe.count("kind='growth-pb'"), 1)

    def test_deletion_and_reset_have_the_same_high_water_even_during_delisting_or_a_skipped_visit(self):
        for delisted, skipped in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(delisted=delisted, skipped=skipped):
                probe = self.opened()
                w = probe.w
                if delisted:
                    w.fx.set_offered(1, False)
                old = w.rows.pop(0)
                probe.sync()
                if not skipped:
                    probe.ask()
                if delisted:
                    w.fx.set_offered(1, True)
                w.rows.insert(0, old)
                probe.sync(1, stage_cnt=1, high_score=900_000, full_combo_cnt=1, crown='gold')
                probe.ask()
                self.assertEqual(probe.count(), 0)
                self.assertEqual(probe.scalar('SELECT COUNT(*) FROM weekly_reward_opportunity'), 0)
                probe.sync(1, stage_cnt=8)
                probe.ask()
                self.assertEqual(probe.count(), 0)
                probe.sync(1, stage_cnt=9, high_score=901_000)
                self.assertIn('900,000 → 901,000', probe.ask())
                self.assertEqual(probe.count(), 2)
                self.assertEqual(probe.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)

    def test_incomplete_publication_preserves_old_floor_and_only_adjacent_complete_later_changes(self):
        for skipped in (False, True):
            with self.subTest(skipped=skipped):
                probe = self.opened()
                w = probe.w
                old = w.rows.pop(0)
                w.now += 240
                w.fx.publish(dict(songs=w.rows, _meta=dict(source=w.fx.source, source_account=w.fx.player,
                             merge_topology=[], synced_at=test_r2c_practice.iso(w.now - 1), full=False)))
                if not skipped:
                    probe.ask()
                probe.sync()
                if not skipped:
                    probe.ask()
                w.rows.insert(0, old)
                probe.sync(1, stage_cnt=1, high_score=900_000, full_combo_cnt=1, crown='gold')
                probe.sync(2, high_score=854_000)
                probe.sync(2, high_score=866_000)
                probe.ask()
                self.assertEqual(probe.count("chart='song:1:course:4'"), 0)
                self.assertEqual(probe.count("chart='song:2:course:4' AND kind='play'"), 2)
                self.assertEqual(probe.count("chart='song:2:course:4' AND kind='growth-pb'"), 2)
                self.assertEqual(probe.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)

    def test_complete_skipped_history_keeps_every_step_once_and_only_one_slot(self):
        probe = self.opened()
        for number in range(5):
            probe.sync(1, high_score=828_000 + number * 1_000)
        probe.ask()
        probe.ask()
        self.assertEqual(probe.count("kind='play'"), 5)
        self.assertEqual(probe.count("kind='growth-pb'"), 5)
        self.assertEqual(probe.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)

    def test_source_change_baselines_existing_scores_and_reuses_the_weekly_slot(self):
        probe = self.opened()
        w = probe.w
        for number, source in ((2, 'hiroba'), (3, 'wahlap')):
            w.fx.source = source
            w.fx.state.records = [(number, w.fx.actor, w.fx.player, 1, 1, source, 0)]
            before = probe.count()
            probe.sync(2, high_score=930_000 + number * 10_000)
            probe.ask()
            self.assertEqual(probe.count(), before)
            probe.sync(2, high_score=935_000 + number * 10_000)
            probe.ask()
            self.assertEqual(probe.count(), before + 2)
            self.assertEqual(probe.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
        self.assertEqual(probe.count("kind='growth-pb'"), 2)
        self.assertIn('960,000 → 965,000', probe.ask('makina 共同经历'))
        self.assertNotIn('950,000 → 955,000', probe.ask('makina 共同经历'))
        comparison = probe.ask('makina 成长对照')
        self.assertIn('960,000', comparison)
        self.assertIn('965,000', comparison)
        self.assertNotIn('950,000', comparison)

    def test_two_authorized_platforms_share_assets_but_never_borrow_the_other_observation(self):
        probe = self.opened()
        fx = probe.w.fx
        onebot, official = fx.actor, 'qq_official:synthetic'
        fx.state.records.append((2, official, fx.player, 1, 1, fx.source, 0))
        fx.actor = official
        probe.ask('makina')
        fx.actor = onebot
        probe.sync(1, high_score=845_000)
        probe.ask()
        event = probe.scalar("SELECT id FROM practice_event WHERE kind='play'")
        assets = probe.w.engine.rebuild(fx.player)
        fx.actor = official
        for page in ('共同经历', '自主练习', '成长对照'):
            text = probe.ask('makina ' + page)
            self.assertIn('当前绑定能核实的练习', text)
            self.assertNotIn('845,000', text)
        self.assertIn('没有找到这一项', probe.ask(f'makina 加入清单 自主 {event}'))
        self.assertEqual(probe.scalar('SELECT COUNT(*) FROM practice_checklist'), 0)
        self.assertEqual(assets, probe.w.engine.rebuild(fx.player))
        probe.sync(1, high_score=865_000)
        probe.ask()
        text = probe.ask('makina 成长对照')
        self.assertIn('845,000', text)
        self.assertIn('865,000', text)
        self.assertIn('+20,000', text)
        self.assertNotIn('820,000', text)
        self.assertNotIn('合成曲 1', probe.ask('makina 周年'))
        self.assertEqual(probe.count("kind='play'"), 2)
        self.assertEqual(probe.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)

    def test_hiroba_badge_requires_an_icon_in_the_comparison_as_well_as_the_ledger(self):
        probe = self.opened('hiroba')
        # The synthetic World supplies valid source icons for ranks 4 and 5 only.
        probe.sync(1, high_score=850_000, best_score_rank=6)
        probe.ask()
        text = probe.ask('makina 成长对照')
        self.assertIn('850,000', text)
        self.assertNotIn('粉雅', text)
        self.assertNotIn('徽章', text)
        self.assertEqual(probe.count("kind='growth-flag'"), 0)
        probe.sync(2, high_score=852_000, best_score_rank=5)
        probe.ask()
        self.assertIn('银粹 → 金雅', probe.ask('makina 成长对照'))
        self.assertEqual(probe.count("kind='growth-flag'"), 1)
