from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import unittest

from fixtures import aggregate, catalog, records, model_rows
from sakura_taiko_core.recommendation.candidates import build_all_stats_from_records
from taiko_bot.recommendation_pilot.cohort import parse_artifact, RATING_DEFINITION, SCORE_DEFINITION
from taiko_bot.recommendation_pilot.six_dimension import build_reference, chart_feature, match
from taiko_bot.recommendation_pilot.optimization import Binding, run_optimization, target_tiers
from taiko_bot.recommendation_pilot.optimization_bot import parse_optimization_request, render_optimization


class SemanticMatchingTests(unittest.TestCase):
    def setUp(self):
        self.stats, self.songs, self.table = build_all_stats_from_records(records(), catalog(), default_ids={})
        self.ref = build_reference(self.stats)
        self.feature = chart_feature(self.songs['26'])

    def test_demand_equals_achieved_dimension_at_same_accuracy(self):
        from taiko_bot.recommendation_pilot.six_dimension import Reference, ATTRIBUTES
        stat = self.stats[0]
        ref = Reference(tuple(getattr(stat, d) for d in ATTRIBUTES), stat.accuracy, 20, 'rating')
        result = match(ref, chart_feature(self.songs['1']), self.table)
        for value in result['ratios'].values():
            self.assertAlmostEqual(value, 1)

    def test_direction_and_lopsided_capacity(self):
        result = match(self.ref, self.feature, self.table)
        for idx, dim in enumerate(result['ratios']):
            capacity = list(self.ref.capacity); capacity[idx] *= .5
            weaker = match(replace(self.ref, capacity=tuple(capacity)), self.feature, self.table)
            self.assertAlmostEqual(weaker['ratios'][dim], result['ratios'][dim] * 2)
            self.assertGreaterEqual(weaker['worstRatio'], result['worstRatio'])
        for dim in ('stamina', 'speed', 'rhythm', 'complex'):
            harder = match(self.ref, dict(self.feature, **{dim: self.feature[dim] * 2}), self.table)
            self.assertGreater(harder['ratios'][dim], result['ratios'][dim])

    def test_missing_dimensions_and_small_reference_abstain(self):
        self.assertIsNone(build_reference(self.stats[:9]))
        self.assertIsNone(chart_feature({'score': 8}))
        self.assertIsNone(match(self.ref, dict(self.feature, speed=0), self.table))
        self.assertIsNone(match(self.ref, dict(self.feature, speed=float('nan')), self.table))

    def test_best20_basis_is_preserved_and_unique(self):
        for basis in ('rating', 'daigouryoku', 'stamina', 'speed', 'accuracy_power', 'rhythm', 'complex'):
            ref = build_reference(self.stats, basis=basis)
            self.assertEqual(ref.basis, basis)
            self.assertEqual(ref.chart_count, 20)
        self.assertIsNone(build_reference(self.stats[:1] * 20))


class OptimizationTests(unittest.TestCase):
    def setup_inputs(self):
        from test_actionability_r11 import score_fixture
        from taiko_bot.recommendation_pilot.actionability import target_hash, SCOPE_FIELDS
        rows = model_rows()
        artifact = parse_artifact(aggregate())
        stats, songs, table = build_all_stats_from_records(records(), catalog(), default_ids={})
        bindings, contexts = {}, {}
        for row in rows:
            action, evidence, as_of = score_fixture()
            canonical = artifact.canonical(row['song_id'], row['level'])
            action.update(canonicalChartId=canonical, catalogRevision=artifact.catalog_revision,
                          sourceHash='synthetic-source', chartRevision='synthetic-chart',
                          intent='score_improvement', subtype='score_target', target_score=row['target_score'])
            action['targetHash'] = target_hash(action)
            evidence['scope'] = {k: action[k] for k in SCOPE_FIELDS}
            evidence['prediction'].update(canonicalChartId=canonical, scoreRevision=action['scoreRevision'])
            evidence['estimate'].update(currentBestScore=row['score'], stableScore=930000,
                                        pbScore=1010000, scoreUpperBound=1200000)
            bindings[canonical] = Binding(canonical, artifact.catalog_revision, 'synthetic-r1',
                action['chartRevision'], action['sourceHash'], RATING_DEFINITION, SCORE_DEFINITION, 'synthetic-verification')
            contexts[canonical] = dict(action=action, evidence=evidence, familyId=f'family:{row["song_id"]}')
        return rows, dict(artifact=artifact, rating_position=10, catalog_revision=artifact.catalog_revision,
            reference=build_reference(stats), features={(r['song_id'], r['level']): chart_feature(songs[str(r['song_id'])]) for r in rows},
            table=table, bindings=bindings, contexts=contexts, as_of=as_of)

    def test_m0_immutable_and_missing_cohort_exact(self):
        rows = model_rows(); before = deepcopy(rows)
        for result in run_optimization(rows).values():
            self.assertEqual(result, before)
        self.assertEqual(rows, before)

    def test_revision_identity_and_samples_exact_fallback(self):
        rows, args = self.setup_inputs()
        for field, value in [('catalog_revision', 'stale'), ('snapshot_revision', 'stale'),
                             ('chart_revision', 'stale'), ('source_hash', 'stale'), ('verification_ref', '')]:
            bad = deepcopy(args)
            bad['bindings'] = {k: replace(v, **{field: value}) for k, v in bad['bindings'].items()}
            self.assertTrue(all(result == rows for result in run_optimization(rows, **bad).values()), field)
        for context in args['contexts'].values():
            context['evidence']['prediction']['stableNeighborCount'] = None
        self.assertTrue(all(result == rows for result in run_optimization(rows, **args).values()))

    def test_target_calibration_rechecks_primary_action_and_order_stable(self):
        rows, args = self.setup_inputs()
        actual = run_optimization(rows, **args)
        self.assertEqual(actual, run_optimization(rows, **args))
        self.assertEqual(actual['M0'], rows)
        daily = actual['M2'][0]
        self.assertEqual(daily['target_score'], 1000000)
        self.assertEqual(daily['suggestedTargetScore'], 930000)
        self.assertEqual(daily['action']['target_score'], 930000)
        self.assertEqual(daily['actionability']['readiness'], 'ready_now')
        self.assertEqual(actual['M1'][0], rows[0])  # original excessive target stays M0
        self.assertEqual([r['song_id'] for r in actual['M2']], [r['song_id'] for r in rows])

    def test_unverified_anchor_and_duplicate_ids(self):
        rows, args = self.setup_inputs()
        del args['bindings']['synthetic:22:4']
        actual = run_optimization(rows, **args)
        for output in actual.values():
            self.assertEqual(output[1], rows[1])
        duplicated = rows + [deepcopy(rows[0])]
        for output in run_optimization(duplicated, **args).values():
            self.assertEqual(output[0], duplicated[0])
            self.assertEqual(output[-1], duplicated[-1])

    def test_invalid_primary_action_cannot_be_repaired_by_calibration(self):
        from taiko_bot.recommendation_pilot.actionability import target_hash
        for mutation in ('hash', 'alias-intent', 'family', 'crown-mismatch'):
            rows, args = self.setup_inputs()
            for context in args['contexts'].values():
                if mutation == 'hash':
                    context['action']['targetHash'] = 'stale'
                elif mutation == 'alias-intent':
                    context['action']['intentType'] = context['action'].pop('intent')
                    context['action']['targetHash'] = target_hash(context['action'])
                elif mutation == 'family':
                    context.pop('familyId')
                else:
                    for row in rows:
                        row['target_key'] = 'full_combo'
            self.assertTrue(all(out == rows for out in run_optimization(rows, **args).values()), mutation)

    def test_calibration_boundaries_no_cohort_inability_claim(self):
        ref = parse_artifact(aggregate()).rows[0]
        estimate = dict(stableScore=990000, pbScore=1020000, scoreUpperBound=1200000)
        tiers = target_tiers(960000, 1010000, ref, estimate)
        self.assertEqual(tiers['daily'], 990000)  # personal PB already above cohort Q75
        self.assertLessEqual(tiers['progress'], 990000 * 1.02)
        for pb, target in [(None, 1000000), (1000000, 1000000), (900000, 1300000)]:
            self.assertTrue(all(v is None for v in target_tiers(pb, target, ref, estimate).values()))

    def test_missing_pb_prediction_samples_cannot_support_progress_or_stretch(self):
        rows, args = self.setup_inputs()
        for context in args['contexts'].values():
            context['evidence']['prediction']['pbNeighborCount'] = None
        for row in run_optimization(rows, **args)['M2']:
            self.assertEqual(row['actionability']['readiness'], 'ready_now')
            self.assertIsNotNone(row['targetTiers']['daily'])
            self.assertIsNone(row['targetTiers']['progress'])
            self.assertIsNone(row['targetTiers']['stretch'])

    def test_bot_versioned_request_and_explanation(self):
        request = parse_optimization_request('试点 R1.1 M3 冲分 紫雅 第2页')
        self.assertEqual((request.model, request.page, request.target_key), ('M3', 2, 'ziya'))
        text = render_optimization(model_rows(), parse_optimization_request('试点 R1.1 M3 综合'))
        self.assertIn('R1.1', text)
        self.assertIn('A 优先尝试：0首', text)
        self.assertIn('本次使用 M0', text)

    def test_bot_priority_is_explicit_and_feedback_keeps_original_index(self):
        rows, args = self.setup_inputs()
        outputs = run_optimization(rows, **args)
        request = parse_optimization_request('试点 R1.1 M3 冲分 紫雅')
        text = render_optimization(outputs['M3'], request, token='synthetic')
        self.assertIn('A · 原序号', text)
        self.assertIn('本次主动作：尝试', text)
        self.assertIn('Daily 日常练习', text)
        self.assertIn('反馈 synthetic <序号>', text)

    def test_same_song_charts_cannot_fill_priority_quota(self):
        from taiko_bot.recommendation_pilot.actionability import compose_priority
        rows, args = self.setup_inputs()
        enriched = run_optimization(rows, **args)['M2']
        enriched[1]['song_id'] = enriched[0]['song_id']
        priority = compose_priority(enriched)
        self.assertEqual(len(priority), 2)
        self.assertEqual(len({r['song_id'] for r in priority}), 2)
