import unittest

from taiko_bot.portfolio.contracts import ChartContext, PlayerSnapshot, plain
from taiko_bot.portfolio.specialist import generate
from taiko_bot.portfolio.specialist_profile import LABELS, _axes


class SpecialistPortfolioTests(unittest.TestCase):
    def snapshot(self, n=10, *, only_weak=6, missing_personal=False, parser_failure=''):
        charts = []
        axes = {d: dict(capacity=1., cutoff=1., headroom=.15 if d == 'rhythm' else .05)
                for d in LABELS}
        legacy = {d: [] for d in LABELS}
        obs = {}
        for i in range(n):
            chart = f'song:{i+1}:course:4'
            family = f'family:{max(i, 1)}'
            has_rhythm = i != 0 and chart != parser_failure
            feature = {'叩き分け': 40, '平均密度': 67}
            charts.append(ChartContext(chart, family, 'test', 4, 9, 100, {}, dict(
                feature=feature, rhythm=dict(eligibleForProfile=has_rhythm,
                    features=dict(longestSection=14, ratio12=.4, run12=4)),
                personal_rhythm=dict(status='Unknown'))))
            if not missing_personal:
                ratio = {d: .95 for d in LABELS}
                if i >= only_weak:
                    ratio['rhythm'] = .4
                obs[chart] = dict(actual={d: .9 for d in LABELS}, demand={d: 1.02 for d in LABELS},
                                  ratios=ratio, accuracy=.9, recentPositive=False)
            legacy['rhythm'].append(chart)
        profile = dict(axes=axes, weak=['rhythm'], legacy=legacy, legacySource={},
                       observations=obs, recentObservedImprovements=0, referenceCharts=20)
        return PlayerSnapshot('pub', 'score', 'catalog', '2026-11-30T09:00:00+08:00',
                              tuple(charts), {'specialist': profile})

    def test_minimum_counts_unique_songs_and_reports_three_way_comparison(self):
        snapshot = self.snapshot()
        result = generate(snapshot)
        actions = result.candidates
        self.assertEqual(len(actions), 6)
        self.assertGreaterEqual(sum(bool(a.weak_dimensions) for a in actions), 3)
        families = {c.chart_id: c.family for c in snapshot.charts}
        self.assertEqual(len({families[a.chart_id] for a in actions}), 6)
        comp = result.diagnostics['comparison']
        self.assertEqual(len(comp['rhythmFeatures']), 6)
        self.assertEqual(comp['sixToRhythm']['overlap'], len(set(comp['sixDimension']) & set(comp['sixDimensionRhythm'])))
        self.assertTrue(comp['legacyToRhythm']['retained'])
        self.assertTrue(any(a.evidence.details['rhythmFeatures'] for a in actions))

    def test_structure_or_population_cannot_create_personal_weakness(self):
        snapshot = self.snapshot(missing_personal=True)
        result = generate(snapshot)
        self.assertEqual(result.candidates, ())
        self.assertEqual(result.diagnostics['weakShortfall'], 3)

    def test_reports_shortfall_and_abstains_on_individual_parser_failure(self):
        snapshot = self.snapshot(n=5, only_weak=1, parser_failure='song:3:course:4')
        result = generate(snapshot)
        self.assertEqual(len(result.candidates), 4)
        self.assertEqual(result.diagnostics['weakShortfall'], 2)
        failed = next(a for a in result.candidates if a.chart_id == 'song:3:course:4')
        self.assertFalse(failed.evidence.details['rhythmFeatures'])
        self.assertTrue(any(a.evidence.details['rhythmFeatures'] for a in result.candidates))

    def test_normalization_invariant_and_balanced_profile_has_no_invented_weakness(self):
        rows = [dict(id=str(i), maximum={d: 10. for d in LABELS},
                     actual={d: 5. if d=='speed' else 9. for d in LABELS}) for i in range(24)]
        axes, weak = _axes(rows, {'1', '2'})
        self.assertEqual(weak, ['speed'])
        self.assertEqual(axes['speed']['recentImprovedTop20'], 2)
        for row in rows:
            row['maximum']['speed'] *= 100
            row['actual']['speed'] *= 100
        self.assertEqual(_axes(rows, ())[1], weak)
        for row in rows:
            row['actual']['speed'] = 900
        self.assertEqual(_axes(rows, ())[1], [])

    def test_unplayed_requires_original_axis_support_and_never_counts_as_zero(self):
        from dataclasses import replace
        snapshot = self.snapshot(n=1)
        chart = replace(snapshot.charts[0], current_pb=None)
        ctx = plain(snapshot.context)
        obs = ctx['specialist']['observations'][chart.chart_id]
        obs.update(actual={}, accuracy=None)
        new = replace(snapshot, context=ctx, charts=(chart,))
        action, = generate(new).candidates
        self.assertIn('尚无', action.status)
        self.assertIsNone(action.evidence.details['fit']['current'])
        ctx['specialist']['legacy']['rhythm'] = []
        self.assertEqual(generate(replace(new, context=ctx)).candidates, ())

    def test_saturated_or_over_demanded_chart_is_ineligible(self):
        snapshot = self.snapshot()
        context = plain(snapshot.context)
        obs = context['specialist']['observations']
        for sample in obs.values():
            sample['accuracy'] = 1
        obs[next(iter(obs))].update(accuracy=.8, ratios={d: 1.16 for d in LABELS})
        limited = PlayerSnapshot('pub', 'score', 'catalog', snapshot.as_of, snapshot.charts, context)
        self.assertEqual(generate(limited).candidates, ())
