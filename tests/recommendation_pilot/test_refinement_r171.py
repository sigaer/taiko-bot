from copy import deepcopy
import unittest

from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16
from taiko_bot.recommendation_pilot.refinement_r171 import refine_delivery
from taiko_bot.recommendation_pilot.actionability import target_hash, compose_priority
from test_cohort_models_r15 import row, NOW
from test_target_context_r16 import inputs


def authority(rows, blocked=()):
    return {'charts': {f"{r['song_id']}:{r['level']}": {
        'chartId': f"song:{r['song_id']}:course:{r['level']}",
        'policies': {'cn_current_playable': {'eligible': r['song_id'] not in blocked}}}
        for r in rows}}


class RefinementR171Tests(unittest.TestCase):
    def test_unavailable_difficulty_filtered_before_full_pool_refill_m0_is_projection(self):
        rows = [row(i) for i in range(1, 22)]
        run = run_models_r16(rows[:20], candidate_pool=rows, as_of=NOW)
        frozen = deepcopy(run)
        result = refine_delivery(run, authority=authority(rows, blocked=(1,)))
        self.assertEqual(run, frozen)
        self.assertEqual(len(result['models']['M0']), 19)
        self.assertNotIn(21, [r['song_id'] for r in result['models']['M0']])
        for model in ('M1', 'M2', 'M3'):
            self.assertEqual(len(result['models'][model]), 20)
            self.assertEqual(result['models'][model][-1]['song_id'], 21)
            self.assertNotIn(1, [r['song_id'] for r in result['models'][model]])

    def test_all_eligible_is_exact_noop_on_rank_target_and_priority(self):
        source, personal, reference, now = inputs(901000)
        key = reference['distribution']['canonicalChartId']
        run = run_models_r16([source], personal_by_chart={key:personal}, as_of=now)
        result = refine_delivery(run, authority=authority([source]), personal_by_chart={key:personal})
        for model in ('M0', 'M1', 'M2', 'M3'):
            self.assertEqual(result['models'][model], run['models'][model])
            if model != 'M0':
                self.assertEqual(result['audit'][model]['priority'], run['audit'][model]['priority'])
        self.assertEqual(result['models']['M2'][0]['target_score'], 901000)
        self.assertEqual(result['audit']['M2']['priority'][0]['target_score'], 960000)

    def test_unknown_and_identity_conflict_are_not_displayed_and_no_quality_relaxation(self):
        rows = [row(i) for i in (1, 2, 3)]
        technical = {'song:3:course:4': {'sixDimensionMatch': {
            'version':'bot-r1.3-six-dimension/1', 'status':'available',
            'band':'over-demand', 'targetAxis': {'distanceFromReference':.4}}}}
        run = run_models_r16(rows, technical_by_chart=technical, as_of=NOW)
        catalog = authority(rows)
        del catalog['charts']['1:4']
        catalog['charts']['2:4']['chartId'] = 'song:2:course:5'
        result = refine_delivery(run, authority=catalog)
        self.assertEqual(result['models']['M1'], [])
        self.assertEqual(result['models']['M3'], [])

    def test_technical_veto_is_not_resurrected_to_fill_vacancy(self):
        rows = [row(i) for i in (1, 2)]
        run = run_models_r16(rows, candidate_pool=rows, r13_rows=[rows[0]], as_of=NOW)
        result = refine_delivery(run, authority=authority(rows, blocked=(1,)))
        self.assertEqual(result['models']['M3'], [])

    def test_removed_ready_action_cannot_leave_invalid_priority_ratio(self):
        rows = [row(i) for i in (1, 2)]
        run = run_models_r16(rows, as_of=NOW)
        # Use a valid existing evaluator result for original actions. The
        # delivery filter must recompose, not merely remove a ready member.
        source, personal, _, now = inputs(901000)
        one = run_models_r16([source], personal_by_chart={'song:1:course:4':personal}, as_of=now)
        ready = deepcopy(one['audit']['M2']['priority'][0])
        stretch = deepcopy(ready)
        stretch['song_id'] = 2
        stretch['action']['canonicalChartId'] = 'song:2:course:4'
        stretch['familyId'] = 'song:2'
        stretch['action']['targetHash'] = target_hash(stretch['action'])
        stretch['actionability']['targetHash'] = stretch['action']['targetHash']
        stretch['actionability']['readiness'] = 'reasonable_stretch'
        self.assertEqual(len(compose_priority([ready, stretch], limit=20)), 2)
        run['audit']['M0'] = {'priority':[ready, stretch]}
        result = refine_delivery(run, authority=authority(rows, blocked=(1,)))
        self.assertEqual(result['audit']['M0']['priority'], [])

    def test_zero_quota_and_no_catalog_have_no_recommendations(self):
        run = run_models_r16([row(1)], as_of=NOW)
        for result in (refine_delivery(run, authority={}),
                       refine_delivery(run, authority=authority([row(1)]), limit=0)):
            self.assertTrue(all(not rows for rows in result['models'].values()))


if __name__ == '__main__':
    unittest.main()
