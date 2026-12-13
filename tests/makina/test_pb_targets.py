"""Score decisions on an identical chart, including the actual Bot projection."""
from copy import deepcopy
from datetime import timedelta
import os
import tempfile
from unittest.mock import patch
from types import SimpleNamespace
from unittest import TestCase

from taiko_bot.portfolio import batch_selection, intensity_material, makina_display, outcomes
from taiko_bot.portfolio import pb_targets, policy, presentation
from taiko_bot.portfolio.inputs import action_id
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio import display_capacity
from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash, verified_target
from tests.recommendation_pilot.test_actionability_r11 import score_fixture
from test_practice_intensity import candidates, visible


def fixture(n=1, challenge=970000):
    rows, dataset, structures, checks = [], {}, {}, {}
    for i, row in enumerate(candidates()[:n], 1):
        scope, evidence, now = score_fixture()
        cid = row['chart_id']
        scope['canonicalChartId'] = evidence['scope']['canonicalChartId'] = cid
        evidence['prediction']['canonicalChartId'] = cid
        scope['targetHash'] = target_hash(scope)
        stable = dict(action=scope, actionability=evaluate(scope, evidence, as_of=now), familyId=row['family'])
        proposed = dict(scope, target_score=challenge)
        proposed['targetHash'] = target_hash(proposed)
        details = dict(scoreCeiling=1000000, chartSourceHash='chart', stableSource='V1',
                       b4ValidUntil=(now + timedelta(days=30)).isoformat(),
                       models=dict(V1=dict(stable=960000, pb=990000, residual=.02)),
                       challengeB4=evaluate(proposed, evidence, as_of=now) if challenge else None)
        row.update(target=950000, goal='稳定达到 950,000 分', currentScore=900000, challenge=challenge,
                   lifecycle=dict(field='high_score', threshold=950000),
                   evidence=dict(b4=stable, details=details, summary='原目标'))
        row['actionId'] = action_id(row)
        rows.append(row)
        dataset[i, 4] = SimpleNamespace(main_constant=8.0, total_notes=500)
        structures[cid] = dict(sourceHash='chart', notes=500)
        checks[cid] = evidence
    return dict(pool=rows, song_map=dataset, structures=structures, checks=checks, as_of=now)


def targets(pool, **kwargs):
    return [s[0]['target'] for s in visible(pool, **kwargs)]


class PBTargetTests(TestCase):
    def test_score_evidence_identity_and_actual_completion(self):
        inputs = fixture()
        original = deepcopy(inputs)
        rows = intensity_material.bind(**inputs)
        self.assertEqual(inputs, original)
        self.assertEqual(targets(rows), [925000, 940000, 970000])
        self.assertEqual(batch_selection.select(rows, set()), rows[:1])
        self.assertEqual(len({r['actionId'] for r in rows}), 4)
        for label, (a,) in zip(('轻松', '均衡', '挑战'), visible(rows), strict=True):
            score = a['target']
            self.assertEqual(a['actionId'], action_id(a))
            self.assertIsNone(a['challenge'])
            b4 = a['evidence']['b4']
            self.assertTrue(verified_target(b4))
            self.assertEqual(b4['action']['target_score'], score)
            self.assertEqual(b4['actionability'], evaluate(
                b4['action'], inputs['checks'][a['chart_id']], as_of=inputs['as_of']))
            card = makina_display.card(a)
            self.assertTrue(makina_display.valid_card(card))
            self.assertFalse(outcomes.goal_state(card, dict(high_score=score - 1)))
            self.assertTrue(outcomes.goal_state(card, dict(high_score=score)))
            self.assertIn(f'{score:,}', presentation._bot_card(a).lines[0])
            self.assertIn(label, presentation.viewer_card(a).lines[0])
        self.assertEqual(policy.current_evidence(rows, (inputs['as_of'] + timedelta(days=31)).isoformat())[0], [])

    def test_stretch_cap_and_fixed_song_mix_preserve_three_scores(self):
        rows = intensity_material.bind(**fixture(n=4))
        low, mid, high = visible(rows)
        self.assertEqual(sum(a['target'] == 970000 for a in high), 2)
        for a, b, h in zip(low, mid, high, strict=True):
            self.assertEqual(len({r['chart_id'] for r in (a, b, h)}), 1)
            self.assertLess(a['target'], b['target'])
            self.assertLess(b['target'], h['target'])

    def test_verified_high_below_forecast_and_no_stretch(self):
        for proposal, expected in ((955000, 955000), (980000, 950000), (None, 950000)):
            rows = intensity_material.bind(**fixture(challenge=proposal))
            self.assertEqual(targets(rows), [925000, 940000, expected])

    def test_local_transfer_and_tight_space_never_exceed_admitted_upper(self):
        inputs = fixture(challenge=None)
        base = inputs['pool'][0]
        base['evidence'] = dict(summary='局部', details=dict(
            scoreCeiling=1000000, localIQR=.01, localUpper=920000, independentFamilies=3,
            chartSourceHash='chart', evidenceValidUntil=(inputs['as_of'] + timedelta(days=10)).isoformat()))
        base.update(target=920000, lifecycle=dict(field='high_score', threshold=920000))
        base['actionId'] = action_id(base)
        rows = intensity_material.bind(**inputs)
        self.assertEqual(targets(rows), [910000, 916000, 920000])
        self.assertTrue(all(not a['evidence'].get('b4') for a in rows))
        self.assertEqual(pb_targets.scores(900050, 901050, 901200), (901100, 901200))
        self.assertEqual(pb_targets.scores(900050, 901050, 901300), (901100, 901200))
        self.assertEqual(pb_targets.scores(759000, 760000, 760000), (760000, 760000))

    def test_no_new_scores_with_unusable_evidence(self):
        for reason in ('missing', 'stale', 'scope', 'current', 'missing_estimate', 'missing_error'):
            inputs = fixture(challenge=None)
            row = inputs['pool'][0]
            raw = inputs['checks'][row['chart_id']]
            if reason == 'missing':
                inputs['checks'].clear()
            elif reason == 'stale':
                inputs['as_of'] += timedelta(days=31)
            elif reason == 'scope':
                raw['scope']['scoreRevision'] = 'other'
            elif reason == 'missing_estimate':
                raw['estimate'] = None
            elif reason == 'current':
                raw['estimate']['currentBestScore'] += 100
            else:
                row['evidence']['details']['models']['V1'].pop('residual')
            self.assertEqual(len(intensity_material.bind(**inputs)), 1, reason)

    def test_invalidations_do_not_reintroduce_a_lower_target_or_missing_chart(self):
        rows = intensity_material.bind(**fixture())
        self.assertEqual(visible(rows, invalidated=[rows[0]['actionId']]), [[], [], []])
        easy = next(a['actionId'] for a in rows if a['kind'] == pb_targets.LIGHT)
        self.assertEqual(targets(rows, invalidated=[easy]), [950000, 950000, 970000])

    def test_extra_balanced_slots_use_their_own_score(self):
        rows = intensity_material.bind(**fixture(n=6))
        policy_data = dict(version=display_capacity.VERSION, limit=6)
        batch = batch_selection.select_display(rows, dict(activeIds=[], invalidated=[], policyVersion=policy.R3,
                                                          displayPolicy=policy_data))
        self.assertEqual([a['target'] for a in batch], [940000] * 6)

    def test_new_target_is_applied_only_when_a_new_sheet_is_delivered(self):
        inputs = fixture()
        rows = intensity_material.bind(**inputs)
        data = dict(candidatePool=rows, catalogRevision='synthetic', cohortRevision='synthetic',
                    coreVersion='qa', modelVersions={}, scoringAssumption={}, policyVersion=policy.R3)
        current = dict(_meta=dict(source='wahlap', source_account='7'), songs=[])

        def query(operation='query'):
            return store.query('p1', 'p1', current, lambda: data, operation=operation,
                               policy_version=policy.R3, material_key='synthetic')

        with (tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root,
              patch('taiko_bot.portfolio.batch._time', return_value=inputs['as_of'].isoformat()),
              patch('taiko_bot.portfolio.practice_preferences.saved') as saved):
            store = BatchStore(root, '7', makina_root=root)
            held = None
            for intensity, target in [('轻松', 925000), ('均衡', 940000), ('挑战', 970000)]:
                saved.return_value = dict(focus='均衡', intensity=intensity)
                if held:
                    self.assertEqual(query()['displayActions'], held['displayActions'])
                batch = query('rotate' if held else 'query')
                self.assertEqual(store.held_sheet(), held)
                self.assertEqual(batch['displayActions'][0]['target'], target)
                store.deliver(batch['batchId'], presentation.project_bot(batch).action_ids, record_sheet=True)
                held = store.held_sheet()
                self.assertEqual(held['displayActions'][0]['lifecycle']['threshold'], target)

    def test_conflicting_flag_and_wrong_family_cannot_reuse_the_pb_check(self):
        inputs = fixture()
        base = inputs['pool'][0]
        rows = intensity_material.bind(**inputs)
        badge = dict(base, module='flag', kind='flag_jinya', target=940000, actionId='badge',
                     evidence=dict(b4=base['evidence']['b4'],
                                   details=dict(observedRank=3, targetRank=4, scoreline=940000)))
        self.assertEqual(targets(rows + [badge]), [925000, 950000, 970000])
        base['evidence']['b4']['familyId'] = 'unrelated'
        self.assertEqual(len(intensity_material.bind(**inputs)), 1)

    def test_rounding_around_the_minimum(self):
        for current in range(899901, 900001):
            minimum = current + 1000
            for stable in range(901000, 903000, 100):
                easy, middle = pb_targets.scores(current, minimum, stable)
                self.assertTrue(minimum <= easy <= middle <= stable)
                if stable - minimum >= 200:
                    self.assertTrue(easy < middle < stable)
