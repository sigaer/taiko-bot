"""The standing of a goal follows the valid current score, also where its history has a gap."""
from copy import deepcopy
import os
from pathlib import Path
import sqlite3
import tempfile
from unittest import TestCase

from experience import World
from taiko_bot.makina.held_progress import read
from taiko_bot.makina.service import sync_sheet_delivery
from taiko_bot.portfolio.presentation import project_held
from taiko_bot.practice_status import closed, label, reached


class UnverifiedStandingTests(TestCase):
    def test_standing_reads_the_domain_fact_and_never_compares_scores_itself(self):
        goal = dict(module='pb', currentScore=820000, target=900000)
        # A value above the target is not a standing: only the fact's own verdict is.
        self.assertEqual(label(goal, dict(state='unknown', current=980000)), '继续练习')
        self.assertEqual(label(goal, dict(state='unknown', current=980000, met=True)), '已达成目标')
        self.assertEqual(label(goal, dict(state='achieved', current=None)), '已达成目标')
        self.assertEqual(label(goal, dict(state='invalid', met=True)), '目标已失效')
        self.assertFalse(reached(dict(state='invalid', met=True)))
        for state, text in (('pending', '待游玩'), ('played', '已游玩 · 尚未达成'), ('progressed', '有进展'),
                            ('unknown', '继续练习')):
            self.assertEqual(label(goal, dict(state=state, met=False)), text)
        for met in (None, 1, 'True'):
            self.assertFalse(reached(dict(state='unknown', met=met)))
        self.assertEqual(label({}, {}), '继续练习')

    def test_closed_share_starts_at_the_frozen_baseline_and_never_reports_a_finished_gap(self):
        goal = dict(module='pb', currentScore=820000, target=900000)
        self.assertEqual(closed(goal, dict(score=860000)), 50)
        self.assertEqual(closed(goal, dict(score=860000, start=800000)), 60)
        self.assertEqual(closed(goal, dict(score=899999)), 99)
        self.assertEqual(closed(goal, dict(score=950000)), 99)
        for fact in (dict(score=820000), dict(score=None), dict(score=True), {}):
            self.assertIsNone(closed(goal, fact))
        self.assertIsNone(closed(dict(module='crown', currentScore=1, target=2), dict(score=2)))
        self.assertEqual(label(goal, dict(state='unknown', met=False, score=860000)), '有进展 · 完成 50%')
        self.assertEqual(label(goal, dict(state='played', met=False, score=820000)), '已游玩 · 尚未达成')

    def test_a_history_gap_still_shows_goals_the_current_score_meets_but_never_forges_completion(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as scratch:
            w = World(scratch)
            f = w.fx
            sync_sheet_delivery(f.reader, f.actor, f.player, w.engine, w.now)
            original_receipt = f.store.held_receipt()
            with sqlite3.connect(w.path) as c:
                baseline = c.execute('select id,spec,baseline,started_at from practice_target order by id').fetchall()
                rewards = c.execute('select * from reward').fetchall()
            w.play()
            w.play()
            w.play()
            # Retain the same bounded tail as production maintenance. The missing
            # intermediate receipt prevents a historical completion certification.
            with f.reader.grant(f.actor) as g:
                missing = g._view.parent(max_metadata_bytes=8*1024**2).parent(max_metadata_bytes=8*1024**2)
                (missing.store.commits/(missing.manifest['commitId']+'.json')).unlink()
                held = g._batch.held_sheet()
                held = dict(held, displayActions=[dict(a,status='已通关' if a['module']=='crown' else '银粹',
                                                       currentScore=820000) for a in held['displayActions']])
                ids = [a['actionId'] for a in held['displayActions']]
                facts = read(g,w.path,held['batchId'],ids,w.now)
                self.assertTrue(facts)
                self.assertEqual({v['state'] for v in facts.values()}, {'unknown'})
                original_facts = deepcopy(facts)
                shown = project_held(held,facts)
                cards = [c for s in shown.sections for c in s.cards]
                met = {a['actionId'] for a in held['displayActions'] if facts[a['actionId']]['met'] is True}
                self.assertTrue(met)
                self.assertTrue(any(v['met'] is not True for v in facts.values()))
                self.assertEqual({c.action_id for c in cards if c.done}, met)
                self.assertTrue(all(c.progress=='已达成目标' for c in cards if c.done))
                self.assertFalse(any(c.progress in ('已达成目标','暂时无法确认') for c in cards if not c.done))
                self.assertEqual(facts,original_facts)
                # The rotation picture shows the same standing; it grants nothing by itself.
                settled = [c for s in project_held(held,facts,settlement=True).sections for c in s.cards]
                self.assertEqual({c.action_id for c in settled}, met)
                self.assertTrue(all(c.done for c in settled))
            self.assertEqual(f.store.held_receipt(),original_receipt)
            with sqlite3.connect(w.path) as c:
                self.assertEqual(c.execute('select id,spec,baseline,started_at from practice_target order by id').fetchall(),baseline)
                self.assertEqual(c.execute('select * from reward').fetchall(),rewards)
                self.assertEqual(c.execute('select count(*) from practice_event').fetchone(),(0,))

    def test_practice_details_use_the_same_standing_without_completing_the_goal(self):
        from test_presentation import state, catalog
        from taiko_bot.makina.display_projection import project
        from taiko_bot.makina.presentation import render
        from taiko_bot.makina.qq import Command

        data=state('score_growth')
        data.update(continuous=True,practice_total=1)
        data['missions'][0]['progress']=dict(state='unknown',current=980000,met=True,score=980000,reward='open')
        screen=project(Command('详情',number=16),data,catalog())
        self.assertEqual(screen.practices[0].progress_label,'已达成目标')
        self.assertNotEqual(screen.practices[0].status,'已完成')
        reply=render(screen)
        self.assertIn('已达成目标',reply.text)
        self.assertTrue(reply.card.panels[0].complete)
        self.assertNotIn('进度会自动更新',reply.text)
        self.assertNotIn('本周奖励',reply.text)
        data['missions'][0]['progress']=dict(state='unknown',current=880000,met=False,score=880000,reward='open')
        open_goal=render(project(Command('详情',number=16),data,catalog()))
        self.assertNotIn('已达成目标',open_goal.text)
        self.assertFalse(open_goal.card.panels[0].complete)
        self.assertIn('进度会自动更新',open_goal.text)
