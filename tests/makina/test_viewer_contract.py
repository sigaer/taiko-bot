"""Export real Viewer DTOs for validation by the Viewer v1 decoder."""
from copy import deepcopy
import json
import os
from pathlib import Path
import unittest

from test_recommendation_preferences import pool, state
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch_selection import select_display
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio import practice_preferences as prefs
from taiko_bot.portfolio.presentation import project_bot, project_viewer
from taiko_bot.portfolio.viewer_contract import snapshot


def batch(actions, limits):
    return dict(batchId='1'*32, sourcePublicationId='2'*32, sourceSequence=1,
                fingerprint='3'*64, generatedAt='2026-12-11T12:00:00+08:00',
                catalogRevision='synthetic', cohortRevision='synthetic',
                displayActions=actions, displayLimits=limits)


class ViewerContractTests(unittest.TestCase):
    def test_all_preferences_preserve_the_complete_bot_delivery(self):
        actions = pool()
        for action in actions:
            action['actionId'] = digest(action['actionId'])
        cases = []
        for focus in prefs.CONFIG['focus']:
            for intensity in prefs.CONFIG['intensities']:
                preferences = dict(focus=focus, intensity=intensity)
                chosen = select_display(actions, state(preferences))
                frozen = batch(chosen, prefs.limits(preferences, 4))
                before = deepcopy(frozen)
                wire = snapshot(project_viewer(frozen))
                self.assertEqual(tuple(wire['modules']), tuple(QUOTAS))
                self.assertEqual({m: len(cards) for m, cards in wire['modules'].items()}, frozen['displayLimits'])
                ids = [card['actionId'] for cards in wire['modules'].values() for card in cards]
                self.assertEqual(len(set(ids)), len(ids))
                self.assertEqual(ids, list(project_bot(frozen).action_ids))
                for module, cards in wire['modules'].items():
                    originals = [a for a in chosen if a['module'] == module]
                    self.assertEqual([card['actionId'] for card in cards], [a['actionId'] for a in originals])
                    self.assertTrue(all(card['module'] == module for card in cards))
                self.assertEqual(len(project_bot(frozen).action_ids), 16)
                self.assertEqual(frozen, before)
                cases.append(dict(preferences=preferences, delivered=ids, snapshot=wire))
        (Path(os.environ['QA_EVIDENCE_DIR'])/'viewer-preferences-contract.json').write_text(
            json.dumps(cases, ensure_ascii=False, allow_nan=False))

    def test_large_candidate_pool_does_not_expose_undelivered_cards(self):
        actions = pool()
        limits = prefs.limits(dict(focus='成绩'), 4)
        frozen = batch(actions, limits)
        self.assertEqual(project_viewer(frozen).action_ids, project_bot(frozen).action_ids)
        self.assertEqual(len(project_viewer(frozen).action_ids), 16)

    def test_sparse_and_empty_modules_stay_sparse(self):
        frozen = batch(pool()[:2], dict.fromkeys(QUOTAS, 6))
        wire = snapshot(project_viewer(frozen))
        self.assertEqual({module: len(cards) for module, cards in wire['modules'].items()},
                         dict(pb=2, flag=0, specialist=0, crown=0))
