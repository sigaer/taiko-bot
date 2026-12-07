"""A missing history interval must not turn current standing into a system error."""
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
from taiko_bot.practice_status import unverified_label


class UnverifiedStandingTests(TestCase):
    def test_measurements_are_separate_from_when_the_goal_was_completed(self):
        for module, field, target, below, reached in (
                ('pb','high_score',900000,899999,900000),
                ('flag','best_score_rank',5,4,5),
                ('crown','clear_cnt',1,0,1),
                ('crown','full_combo_cnt',1,1,2),
                ('crown','dondaful_combo_cnt',1,2,3)):
            goal = dict(module=module, lifecycle=dict(field=field,threshold=target))
            self.assertEqual(unverified_label(goal, below), '继续练习')
            self.assertEqual(unverified_label(goal, reached), '当前已达标')
            for unknown in (None, True, -1, '900000'):
                self.assertEqual(unverified_label(goal, unknown), '继续练习')
        self.assertEqual(unverified_label(dict(module='specialist'), 900000), '继续练习')

    def test_real_collected_parent_receipt_keeps_current_standing_but_never_forges_completion(self):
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
                self.assertTrue(any(c.progress=='当前已达标' for c in cards))
                self.assertTrue(any(c.progress=='继续练习' for c in cards))
                self.assertFalse(any(c.done for c in cards))
                self.assertFalse(any(c.progress=='暂时无法确认' for c in cards))
                self.assertEqual(facts,original_facts)
                self.assertEqual(shown.action_ids, tuple(ids))
                self.assertFalse(any(s.cards for s in project_held(held,facts,settlement=True).sections))
            self.assertEqual(f.store.held_receipt(),original_receipt)
            with sqlite3.connect(w.path) as c:
                self.assertEqual(c.execute('select id,spec,baseline,started_at from practice_target order by id').fetchall(),baseline)
                self.assertEqual(c.execute('select * from reward').fetchall(),rewards)
                self.assertEqual(c.execute('select count(*) from practice_event').fetchone(),(0,))

    def test_practice_details_use_the_same_standing_without_marking_a_verified_goal(self):
        from test_presentation import state, catalog
        from taiko_bot.makina.display_projection import project
        from taiko_bot.makina.presentation import render
        from taiko_bot.makina.qq import Command

        data=state('score_growth')
        data.update(continuous=True,practice_total=1)
        data['missions'][0]['progress']=dict(state='unknown',current=980000,reward='open')
        screen=project(Command('详情',number=16),data,catalog())
        self.assertEqual(screen.practices[0].progress_label,'当前已达标')
        reply=render(screen)
        self.assertIn('当前已达标',reply.text)
        self.assertFalse(reply.card.panels[0].complete)
        self.assertNotIn('本周奖励',reply.text)
