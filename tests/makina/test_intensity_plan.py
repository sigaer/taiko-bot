"""Paired checks at the R3 pool, selection, presentation and completion boundaries."""
from copy import deepcopy
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from taiko_bot.portfolio import batch_selection, intensity_material, makina_display, outcomes, policy
from taiko_bot.portfolio import practice_preferences, presentation, r3_special
from taiko_bot.portfolio.inputs import action_id
from taiko_bot.portfolio.practice_intensity import measure
from taiko_bot.recommendation_pilot.actionability import POLICY_VERSION, target_hash
from test_practice_intensity import candidates, visible


def pb_material():
    row = candidates()[0]
    row.update(target=900000, challenge=910000, lifecycle=dict(field='high_score', threshold=900000))
    scope = dict(canonicalChartId=row['chart_id'], intent='score_improvement', subtype='score_target',
                 target_score=row['target'], sourceHash='metadata', horizon='near_term')
    scope['targetHash'] = target_hash(scope)
    check = dict(policyVersion=POLICY_VERSION, evaluationScope='target_actionability', missingEvidence=[],
                 evidenceRefs=['prediction'], evaluatorId='b4-contract:score_target')
    verdict = dict(check, readiness='reasonable_stretch',
                   targetHash=target_hash(dict(scope, target_score=row['challenge'])))
    initial = dict(check, readiness='ready_now', targetHash=scope['targetHash'])
    row['evidence'] = dict(b4=dict(action=scope, actionability=initial, familyId=row['family']),
                           details=dict(chartSourceHash='chart', scoreCeiling=1000000, challengeB4=verdict,
                                        models=dict(V1=dict(stable=900000, pb=920000)),
                                        b4ValidUntil='2026-12-10T00:00:00+00:00'))
    row['actionId'] = action_id(row)
    return [row], {(1, 4): SimpleNamespace(main_constant=8.45, total_notes=600)}, {
        row['chart_id']: dict(notes=600, sourceHash='chart')}


class IntensityPlanTests(TestCase):
    def test_challenge_keeps_frozen_peers_and_rechecks_the_new_threshold(self):
        from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary
        from taiko_bot.portfolio.viewer_facts import _cohort
        pool, dataset, index = pb_material()
        row = pool[0]
        peers = dict(playerCount=63, effectiveSampleSize=52, q25=890000, q50=905000, q75=908000)
        row['evidence']['details'].update(cohortSource='local-userdata',
            cohort=cohort_summary(peers, row['currentScore'], stable=900000, challenge=910000))
        stable, challenge = intensity_material.bind(pool, dataset, index)
        old = stable['evidence']['details']
        new = challenge['evidence']['details']
        self.assertEqual(_cohort(old), _cohort(new))
        self.assertEqual(_cohort(new)[1], 'available')
        self.assertEqual(old['cohort']['positions']['stable'], 'q25_to_q50')
        self.assertEqual(new['cohort']['positions']['stable'], 'above_q75')

    def test_challenge_has_own_scope_and_completion_and_only_appears_on_hard(self):
        pool, dataset, index = pb_material()
        before = deepcopy(pool)
        stable, challenge = rows = intensity_material.bind(pool, dataset, index)
        self.assertEqual(before, pool)
        self.assertNotEqual(stable['actionId'], challenge['actionId'])
        self.assertEqual(challenge['actionId'], action_id(challenge))
        self.assertEqual(batch_selection.select(rows, set()), [stable])
        self.assertEqual(visible(rows), [[stable], [stable], [challenge]])
        self.assertEqual(visible(rows, invalidated=[challenge['actionId']]), [[stable]] * 3)
        self.assertEqual(policy.current_evidence(rows, '2026-12-11T00:00:00+00:00')[0], [])
        b4 = challenge['evidence']['b4']
        self.assertEqual(b4['actionability']['targetHash'], target_hash(b4['action']))
        self.assertEqual(b4['action']['target_score'], 910000)
        self.assertEqual(batch_selection.visible_tiers([challenge])[challenge['actionId']], 'B')
        card = makina_display.card(challenge)
        self.assertTrue(makina_display.valid_card(card))
        self.assertFalse(outcomes.goal_state(card, dict(high_score=909999)))
        self.assertTrue(outcomes.goal_state(card, dict(high_score=910000)))
        shown = presentation.viewer_card(challenge)
        self.assertIsNone(shown.challenge)
        self.assertIn('挑战 910,000', shown.lines[0])
        self.assertIn('910,000', presentation._bot_card(challenge).lines[0])

    def test_challenge_requires_valid_provenance_and_prediction_bounds(self):
        for field in ('hash', 'scope', 'missing', 'blocked', 'bound', 'overshoot', 'unbound', 'mismatch'):
            with self.subTest(field=field):
                pool, dataset, index = pb_material()
                row = pool[0]
                d = row['evidence']['details']
                if field == 'hash':
                    d['challengeB4']['targetHash'] = 'wrong'
                elif field == 'scope':
                    row['evidence']['b4']['action']['target_score'] += 10
                elif field == 'missing':
                    d['challengeB4']['missingEvidence'] = ['prediction']
                elif field == 'blocked':
                    row['evidence']['b4']['actionability']['readiness'] = 'blocked'
                elif field == 'bound':
                    d['models']['V1']['pb'] = 909000
                elif field == 'overshoot':
                    row['challenge'] = 920000
                    scope = row['evidence']['b4']['action']
                    d['challengeB4']['targetHash'] = target_hash(dict(scope, target_score=920000))
                elif field == 'unbound':
                    dataset[1, 4].total_notes += 1
                else:
                    d['chartSourceHash'] = 'other'
                only, = intensity_material.bind(pool, dataset, index)
                if field in ('unbound', 'mismatch'):
                    self.assertIsNone(measure(only))

    def test_chart_and_personal_difficulty_must_agree(self):
        rows = candidates()
        for i in (0, 60, 120, 180):
            a, b = rows[i:i+2]
            a.update(mainConstant=8, stars=8)
            b.update(mainConstant=7, stars=9)
            self.assertFalse(measure(b).harder_than(measure(a)))
            b.update(mainConstant=9, stars=7)
            self.assertFalse(measure(b).harder_than(measure(a)))
            b.update(stars=9)
            self.assertTrue(measure(b).harder_than(measure(a)))
            if a['module'] == 'crown':
                a.update(totalNotes=100)
                b.update(totalNotes=300)
                self.assertFalse(measure(b).harder_than(measure(a)))

    def test_flag_an_easier_load_cannot_be_hidden_by_a_larger_gap(self):
        a, b = candidates()[60:62]
        for row, peak, overall in ((a, .91, .85), (b, .93, .80)):
            row.update(mainConstant=8)
            row['evidence']['details']['flagChallengeFit'].update(peakLoad=peak, overallLoad=overall)
        self.assertFalse(measure(b).harder_than(measure(a)))
        b['evidence']['details']['flagChallengeFit']['overallLoad'] = .88
        self.assertTrue(measure(b).harder_than(measure(a)))

    def test_conflicting_signals_and_repeats_in_all_directions(self):
        rng = Random(829)
        for focus in practice_preferences.CONFIG['focus']:
            rows = candidates()
            for a in rows:
                a.update(mainConstant=rng.randrange(1, 15), stars=rng.randrange(3, 11),
                         family=f"shared-{rng.randrange(75)}")
            rng.shuffle(rows)
            prev = rows[:20]
            last = {a['family']: 1 for a in prev}
            sheets = visible(rows, focus, lastShown=last, displayIds=[a['actionId'] for a in prev])
            for sheet in sheets:
                self.assertEqual(len({a['family'] for a in sheet}), 16)
            for triple in zip(*sheets, strict=True):
                self.assertEqual(len({last.get(a['family']) for a in triple}), 1)
                for key in ('stars', 'mainConstant', 'demand'):
                    values = [a[key] for a in triple]
                    self.assertEqual(values, sorted(values))

    def test_specialist_reserves_are_bounded_unique_and_keep_native_prefix(self):
        rows = candidates()[120:170]
        offers = []
        for i, a in enumerate(rows):
            a.update(kind='train_complex', weak_dimensions=[])
            a['evidence'].update(confidence='中')
            a['evidence']['details']['fit']['load'] = 1.05 if i >= 26 else .95
            offers.append(('v2', 'complex', i, a))
        rows[27]['family'] = rows[26]['family']
        with patch.object(r3_special, 'resolve', return_value=offers):
            native = r3_special._fuse({})
            extended = r3_special._fuse({}, reserves=True)
        self.assertEqual(extended[:24], native)
        self.assertEqual(len({a['family'] for a in extended}), 36)
        self.assertTrue(all(a['evidence']['details']['fit']['load'] > 1 for a in extended[24:]))
