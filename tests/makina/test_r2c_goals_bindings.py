"""Re-exposure, same-account rebinding, and what can be claimed from a held song."""
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_r2c_practice as practice
from taiko_bot.makina.held_progress import read
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import _prepare
from taiko_bot.portfolio import presentation, sheet_image


class OriginalGoal(unittest.TestCase):
    def setUp(self):
        self.case = practice.Practice()
        self.addCleanup(self.case.doCleanups)
        self.w = self.case.setup_world(rows=3)
        self.fx = self.w.fx
        self.a = self.fx.actor
        self.case.sync(1, high_score=899500)
        self.case.ask()
        self.issue('original')
        self.initial = self.frozen()
        self.assertEqual(len(self.initial), 2)  # ordinary score and attendance
        self.assertIn('普通目标 · 900,000 分', self.case.ask('makina'))

    def issue(self, key, threshold=900000, song=1):
        action = dict(practice.action(song), actionId=key, target=threshold, status='当前分数',
                      currentScore=self.w.rows[song - 1]['high_score'],
                      lifecycle=dict(field='high_score', threshold=threshold))
        sheet = self.fx.offer([action])
        first, = presentation.project_bot(sheet).action_ids
        self.assertEqual(first, key)
        self.w.deliver()
        self.case.ask()

    def switch(self, *, keep=False, renew=False):
        old = self.fx.state.records if keep else []
        self.fx.actor = self.a if renew else 'qq_official:qa-second'
        self.fx.state.records = [(2, self.fx.actor, self.fx.player, 1, 1, self.fx.source, 0), *old]
        self.case.sync()
        self.case.ask()

    def frozen(self):
        return self.case.sql('SELECT id,goal_key,spec,started_at,baseline FROM practice_target ORDER BY id')

    def paid(self):
        return self.case.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id")

    def held(self):
        with self.fx.reader.grant(self.fx.actor) as grant:
            sheet = grant._batch.held_sheet()
            ids = [a['actionId'] for a in sheet['displayActions']]
            facts = read(grant, self.w.path, sheet['batchId'], ids, self.w.now)
        return sheet, facts

    def reference(self, *, met=False, archive=False):
        text = self.case.ask('makina 历史练习' if archive else 'makina 任务')
        self.assertIn('仅供参考', text)
        self.assertIn('不结算目标奖励', text)
        self.assertEqual(text.count('有效的新游玩仍可计入基础成长'), 1)
        for word in ('达成 +', '金合格', '继续练习', self.a, self.fx.actor, json.loads(self.initial[0][-1])['binding']):
            self.assertNotIn(word, text)
        if archive:
            return
        sheet, facts = self.held()
        fact, = facts.values()
        self.assertTrue(fact['display_only'])
        self.assertIs(fact['met'], met)
        card, = (c for s in presentation.project_held(sheet, facts).sections for c in s.cards)
        self.assertEqual(card.progress, '当前达标' if met else None)
        self.assertTrue(card.reference)
        self.assertFalse(card.done or card.golden)
        self.assertFalse(any(s.cards for s in presentation.project_held(sheet, facts, settlement=True).sections))

    def play(self):
        self.case.sync(1, high_score=951000, best_score_rank=6)
        self.case.ask()
        self.case.ask()
        self.assertEqual(self.case.sql('SELECT slot,growth FROM weekly_reward_opportunity'), [(1, 8)])
        self.assertEqual(self.case.scalar("SELECT COUNT(*) FROM reward WHERE kind='PracticeReward'"), 1)

    def test_revoked_original_or_renewed_actor_cannot_claim_the_same_key(self):
        self.same_key()
        self.case.sync()
        self.issue('another-chart', song=2)
        self.reference(archive=True)

    def test_same_actor_new_binding_also_requires_its_own_goal(self):
        self.same_key(renew=True)

    def test_still_authorized_original_can_claim_once_without_a_second_slot(self):
        self.same_key(keep=True)
        self.fx.actor = self.a
        self.case.ask()
        self.case.ask()
        self.assertEqual(self.paid(), [(10, 10)])
        self.assertEqual(self.frozen(), self.initial)
        self.assertEqual(self.case.count("kind='play'"), 1)
        self.assertEqual(self.case.scalar('SELECT COUNT(*) FROM weekly_reward_opportunity'), 1)

    def same_key(self, **options):
        self.switch(**options)
        self.issue('repeated')
        self.assertEqual(self.frozen(), self.initial)
        self.assertEqual(self.case.sql('SELECT target,COUNT(*) FROM practice_target_exposure GROUP BY 1 ORDER BY 1'),
                         [(1, 2), (2, 2)])
        self.reference()
        self.assertNotIn('普通目标', self.case.ask('makina'))
        self.assertIn('还没有适用的目标', self.case.ask('makina 适用目标'))
        self.assertIn('不能选', self.case.ask('makina 加入清单 目标 1'))
        self.play()
        self.reference(met=True)
        self.assertEqual(self.case.count("kind='play' AND json_extract(spec,'$.origin')='self'"), 1)
        self.assertEqual(self.case.count("kind IN ('goal','gold')"), 0)
        self.assertEqual(self.paid(), [])

    def test_a_different_line_has_its_own_binding_and_only_one_reward_for_the_chart(self):
        self.switch(keep=True)
        self.issue('different', threshold=901000)
        self.assertEqual(self.frozen()[:2], self.initial)
        self.assertNotEqual(json.loads(self.frozen()[2][-1])['binding'], json.loads(self.initial[0][-1])['binding'])
        tasks = self.case.ask('makina 任务')
        self.assertIn('901,000 分', tasks)
        self.assertEqual(tasks.count('达成 +6，金合格 +10'), 1)
        self.assertIn('回访练习 · 仅供参考', tasks)
        self.assertIn('普通目标 · 901,000 分', self.case.ask('makina'))
        self.assertIn('普通目标 · 901,000 分', self.case.ask('makina 适用目标'))
        self.play()
        self.assertEqual(self.case.sql("SELECT target_id FROM practice_event WHERE kind='goal'"), [(3,)])
        self.assertEqual(self.paid(), [(10, 10)])
        self.fx.actor = self.a
        self.case.ask()
        self.assertEqual(self.case.sql("SELECT target_id FROM practice_event WHERE kind='goal' ORDER BY target_id"),
                         [(1,), (2,), (3,)])
        self.assertEqual(self.paid(), [(10, 10)])
        self.assertEqual(self.case.count("kind='play'"), 1)

    def test_ordinary_pass_can_upgrade_only_on_the_authorized_original(self):
        self.case.sync(1, high_score=910000)
        self.case.ask()
        self.assertEqual(self.paid(), [(6, 6)])
        self.switch(keep=True)
        self.issue('passed')
        self.reference(met=True)
        self.play()
        self.assertEqual(self.case.count("kind='gold'"), 0)
        self.assertEqual(self.paid(), [(6, 6)])
        self.fx.actor = self.a
        self.case.ask()
        self.case.ask()
        self.assertEqual(self.case.sql("SELECT target_id FROM practice_event WHERE kind='gold'"), [(1,)])
        self.assertEqual(self.paid(), [(6, 6), (4, 4)])
        self.assertEqual(self.frozen(), self.initial)

    def test_unavailable_baseline_cannot_be_replaced_with_a_receipt_snapshot(self):
        with sqlite3.connect(self.w.path) as db:
            db.execute('UPDATE practice_target SET baseline=NULL,started_at=NULL WHERE id=1')
        self.reference()
        self.assertNotIn('普通目标', self.case.ask('makina'))

    def test_later_exposure_cannot_repair_a_mismatched_original_date(self):
        self.case.sync()
        self.issue('again')
        with sqlite3.connect(self.w.path) as db:
            db.execute('UPDATE practice_target SET started_at=started_at+1 WHERE id=1')
        self.reference()
        self.assertNotIn('普通目标', self.case.ask('makina'))

    def test_only_makina_explains_why_the_goal_cannot_pay(self):
        self.switch()
        self.issue('repeat')
        with self.fx.reader.grant(self.fx.actor) as grant:
            reply = _prepare(self.w.engine, grant, parse('makina 任务'), self.w.now).reply
        drawn, render = [], Canvas.render

        def capture(canvas, *args, **kwargs):
            drawn.extend(canvas.strings)
            return render(canvas, *args, **kwargs)

        with patch.object(Canvas, 'render', capture):
            self.assertTrue(render_text_image(reply, available_font('/unused')).getvalue())
        self.assertIn('有效的新游玩仍可计入基础成长', ''.join(drawn))
        sheet, facts = self.held()
        fonts = self.fx.root / 'assets/fonts'
        fonts.mkdir(parents=True)
        for name in ('DDFont.ttf', 'FZPW_GBK.ttf'):
            (fonts / name).symlink_to('/usr/share/fonts/SourceHanSansCN-Medium.otf')
        with patch.object(sheet_image, 'ROOT', self.fx.root), \
                patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            self.assertTrue(presentation.render_image(presentation.project_held(sheet, facts)))
        labels = [c.args[2] for c in draw.call_args_list]
        self.assertIn('仅供参考', ''.join(drawn))
        self.assertIn('不结算目标奖励', ''.join(drawn))
        self.assertIn('换歌请发送「推荐歌曲 换一批」', labels)
        self.assertIn('适当', labels)
        for word in ('参考', '奖励', '已达成 0/1'):
            self.assertNotIn(word, ''.join(labels))
        for strings in (drawn, labels):
            for word in ('继续练习', '金合格', '达成 +', self.a, self.fx.actor):
                self.assertNotIn(word, ''.join(strings))


class DisputedScore(unittest.TestCase):
    def test_owner_sheet_and_rotation_preview_honor_the_last_known_score_pair(self):
        from experience import iso
        from test_r2b_goals import crown, specialist
        from test_rotation_route import RotationRoute
        from taiko_bot.makina.release_calendar import ANCHOR

        for settled in (False, True):
            with self.subTest(settled=settled):
                route = RotationRoute()
                try:
                    route.setUp()
                    c = practice.Practice()
                    c.w = w = route.native_world(pool=[practice.action(1), crown(2), specialist(3)])
                    w.now = ANCHOR + 600
                    w.publish(w.now - 10)
                    route.current, route.publication = w.fx.current, w.fx.publication
                    route.call('query')
                    c.sync()
                    c.ask()
                    c.sync(1, 2, 3, high_score=960000, best_score_rank=7, full_combo_cnt=1,
                           crown='gold', highscore_datetime=iso(w.now - 30))
                    if settled:
                        c.ask()
                    before = c.sql('SELECT id,exp,sand FROM reward ORDER BY id')
                    sheet = self.check_held(route, w, expect_training=True)
                    if settled:
                        self.check_image(w, sheet)
                    # A later query may see the same score but no longer have
                    # enough retained Publications to replay the intervening pair.
                    for _ in range(4):
                        c.sync()
                    with w.fx.reader.grant(w.fx.actor) as grant:
                        missing = grant._view.parent(max_metadata_bytes=8*1024**2).parent(max_metadata_bytes=8*1024**2)
                        (missing.store.commits / (missing.manifest['commitId'] + '.json')).unlink()
                    self.check_held(route, w, expect_training=settled)
                    self.assertEqual(c.sql('SELECT id,exp,sand FROM reward ORDER BY id'), before)
                finally:
                    route.doCleanups()

    def check_held(self, route, w, *, expect_training):
        route.current, route.publication = w.fx.current, w.fx.publication
        route.call('query')
        sheet = route.rendered[-1]
        cards = {card.chart_id: card for section in sheet.sections for card in section.cards}
        self.assertEqual(len(cards), 3)
        self.assertFalse(any(card.golden for card in cards.values()))
        self.assertIsNone(cards['song:1:course:4'].progress)
        self.assertTrue(cards['song:1:course:4'].reference)
        self.assertFalse(cards['song:1:course:4'].done)
        self.assertTrue(cards['song:2:course:4'].done)
        self.assertEqual(cards['song:3:course:4'].done, expect_training)
        with w.fx.reader.grant(w.fx.actor) as grant:
            held = grant._batch.held_sheet()
            ids = [action['actionId'] for action in held['displayActions']]
            facts = read(grant, w.path, held['batchId'], ids, w.now)
            recap = presentation.project_held(held, facts, settlement=True)
            selected = [card for section in recap.sections for card in section.cards]
            self.assertFalse(any(card.golden for card in selected))
            self.assertEqual({c.chart_id for c in selected}, {k for k, c in cards.items() if c.done})
        return sheet

    def check_image(self, w, sheet):
        fonts = w.fx.root / 'assets/fonts'
        fonts.mkdir(parents=True)
        for name in ('DDFont.ttf', 'FZPW_GBK.ttf'):
            (fonts / name).symlink_to('/usr/share/fonts/SourceHanSansCN-Medium.otf')
        with patch.object(sheet_image, 'ROOT', w.fx.root), \
                patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            self.assertTrue(presentation.render_image(sheet))
        labels = [call.args[2] for call in draw.call_args_list]
        self.assertEqual(labels.count('已达成目标'), 2)
        self.assertNotIn('参考', ''.join(labels))
        self.assertNotIn('奖励', ''.join(labels))
        self.assertIn('当前 待确认', labels)
        self.assertNotIn('金合格', ''.join(labels))
