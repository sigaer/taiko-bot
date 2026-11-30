from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from scripts.recommendation_pilot import evidence_r17 as adapter
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from test_training_match_r13 import feature_fixture


def inputs(count=2):
    rows = [dict(song_id=i, level=4, score=800000, target_score=900000) for i in range(1, count+1)]
    current = dict(songs=[dict(song_no=i, level=4, high_score=800000) for i in range(1, count+1)])
    now = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    meta = dict(scoreSha256='new-score-revision', fileTimes=dict(mtime=now.timestamp()-3600))
    authority = dict(charts={f'{i}:4':dict(chartId=f'song:{i}:course:4', officialStar=8,
        policies=dict(cn_current_playable=dict(eligible=True))) for i in range(1, count+1)})
    scope = dict(canonicalChartId='song:1:course:4', chartRevision='exact-chart', sourceHash='exact-hash')
    old = dict(technicalFeatures=feature_fixture(scope),
        scope=dict(scope, scoreRevision='old-score', catalogRevision='old-catalog'),
        sixDimensionMatch=dict(status='available', band='over-demand', capacity='old-player'),
        action=dict(target_score=1), evidence=dict(estimate=dict(stableScore=1)),
        prerequisites=dict(status='unmet'), feedback=dict(training_value='poor'))
    bundle = dict(candidateContexts={'six:stamina': {'old-key':old}},
        playerEvidence={'six:stamina':dict(prerequisites=dict(status='unmet'))},
        currentFingerprint='old-fingerprint', r12Contexts={'old-player-veto':old})
    mapping = dict(charts={f'{i}:4': dict(canonicalChartId=f'song:{i}:course:4',
        chartRevision=f'local-{i}', sourceHash=f'hash-{i}') for i in range(1, count+1)})
    calc = SimpleNamespace(build_all_stats_from_records=Mock(return_value=(['current-stats'],
        {str(i):dict(id=i, level=4) for i in range(1, count+1)}, ['current-table'])),
        identity_inputs=Mock(return_value=({}, [])))
    return dict(current=current, meta=meta, authority=authority, catalog_revision='new-catalog',
        r13_bundle=bundle, mapping=mapping, baselines={'six:stamina':rows, 'goku':rows},
        pools={'six:stamina':rows, 'goku':rows}, calculator=calc, estimator=object(),
        rating_path='current-rating-path', as_of=now)


class CurrentEvidenceTests(unittest.TestCase):
    def run_evidence(self, args, match_band='matched'):
        def predict(row, records, **kwargs):
            return dict(candidateSha256=digest(row), action={}, evidence={}, familyId='song:'+str(row['song_id']),
                diagnostics=dict(scope=kwargs['scope'], cutoff=kwargs['feature_cutoff'].isoformat()
                                 if kwargs['feature_cutoff'] else None, recordsHash=digest(records)))
        with patch.object(adapter, 'build_reference', return_value='current-reference') as reference, \
             patch.object(adapter, 'chart_feature', return_value='current-chart-feature'), \
             patch.object(adapter, 'match_candidate', return_value=dict(status='available', band=match_band)) as match, \
             patch.object(adapter, 'generate_context', side_effect=predict) as personal:
            result = adapter.build_evidence(**args)
        return result, reference, match, personal

    def test_only_chart_structure_survives_old_player_snapshot(self):
        args = inputs(); old = deepcopy(args['r13_bundle'])
        result, reference, match, _ = self.run_evidence(args)
        training = result['modes']['six:stamina']['technicalByChart']['song:1:course:4']
        self.assertEqual(training['technicalRelevance']['status'], 'supported')
        for signal in ('skillStimulus', 'difficultyFit', 'prerequisites'):
            self.assertEqual(training[signal]['status'], 'unknown')
        self.assertEqual(training['currentEvidenceScope']['scoreRevision'], 'new-score-revision')
        self.assertEqual(training['sixDimensionMatch']['band'], 'matched')
        self.assertEqual(result['modes']['six:stamina']['r13Rows'], args['baselines']['six:stamina'])
        reference.assert_called_once_with(['current-stats'], basis='stamina', default_ids={})
        self.assertIn('current-reference', match.call_args_list[0].args)
        self.assertEqual(args['r13_bundle'], old)
        self.assertFalse(result['diagnostics']['oldOwnerVetoesReused'])

    def test_new_player_capacity_veto_can_change_fresh_hybrid_seeds(self):
        args = inputs()
        matched, *_ = self.run_evidence(args)
        overloaded, *_ = self.run_evidence(args, match_band='over-demand')
        self.assertEqual(len(matched['modes']['six:stamina']['r13Rows']), 2)
        self.assertEqual(overloaded['modes']['six:stamina']['r13Rows'], [])
        self.assertEqual(len(args['baselines']['six:stamina']), 2)

    def test_personal_predictions_bind_latest_input_scope_and_actual_observation(self):
        args = inputs(); result, _, _, personal = self.run_evidence(args)
        self.assertEqual(personal.call_count, 2)
        entry = result['modes']['goku']['personalByChart']['song:1:course:4']
        scoped = entry['diagnostics']['scope']
        self.assertEqual(scoped['profile'], digest(args['current']))
        self.assertEqual(scoped['catalogRevision'], 'new-catalog')
        self.assertEqual(scoped['scoreRevision'], 'new-score-revision')
        self.assertEqual(scoped['sourceHash'], 'hash-1')
        self.assertEqual(entry['diagnostics']['recordsHash'], digest(args['current']['songs']))
        self.assertEqual(entry['diagnostics']['cutoff'], '2026-11-30T11:00:00+00:00')
        self.assertEqual(entry['candidateSha256'], digest(args['baselines']['goku'][0]))

    def test_absent_source_or_cutoff_are_not_fabricated_and_inactive_is_local(self):
        args = inputs(3)
        args['meta']['fileTimes'] = {}
        args['mapping']['charts']['2:4'].pop('sourceHash')
        args['authority']['charts']['3:4']['policies']['cn_current_playable']['eligible'] = False
        result, _, _, personal = self.run_evidence(args)
        self.assertEqual(personal.call_count, 1)
        self.assertIsNone(result['diagnostics']['featureCutoff'])
        self.assertIsNone(personal.call_args.kwargs['feature_cutoff'])
        self.assertNotIn('song:2:course:4', result['modes']['goku']['personalByChart'])
        self.assertIn('song:2:course:4', result['modes']['goku']['technicalByChart'])
        self.assertNotIn('song:3:course:4', result['modes']['goku']['metadataByChart'])

    def test_prediction_budget_and_fresh_selected_pool_augmentation(self):
        args = inputs(100)
        result, _, _, personal = self.run_evidence(args)
        self.assertEqual(personal.call_count, 80)
        self.assertEqual(result['diagnostics']['personalPredictionsGenerated'], 80)
        args = inputs(4)
        args['baselines']['goku'] = args['baselines']['goku'][:1]
        args['prediction_candidates'] = {'goku':args['pools']['goku'][1:3]}
        result, _, _, personal = self.run_evidence(args)
        self.assertEqual(personal.call_count, 3)
        self.assertEqual(len(result['modes']['goku']['personalByChart']), 3)

    def test_conflicting_frozen_extractions_are_local_unknown(self):
        args = inputs(); changed = deepcopy(args['r13_bundle']['candidateContexts']['six:stamina']['old-key'])
        changed['technicalFeatures']['binding']['sourceHash'] = 'different'
        args['r13_bundle']['candidateContexts']['six:speed'] = {'other':changed}
        result, *_ = self.run_evidence(args)
        self.assertEqual(result['diagnostics']['conflictingChartExtractions'], ['song:1:course:4'])
        self.assertEqual(result['modes']['six:stamina']['technicalByChart']['song:1:course:4']['technicalRelevance']['status'], 'unknown')
        self.assertEqual(len(result['modes']['goku']['personalByChart']), 2)

    def test_same_chart_different_goals_reuse_core_prediction_but_rebind_action(self):
        args = inputs()
        args['baselines']['jinya'] = [dict(row, target_score=950000) for row in args['baselines']['goku']]
        args['pools']['jinya'] = args['baselines']['jinya']
        result, _, _, personal = self.run_evidence(args)
        self.assertEqual(personal.call_count, 2)
        context = result['modes']['jinya']['personalByChart']['song:1:course:4']
        self.assertEqual(context['candidateSha256'], digest(args['baselines']['jinya'][0]))
        self.assertEqual(context['action']['target_score'], 950000)
        self.assertIn('originalActionability', context['diagnostics'])
