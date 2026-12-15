"""Synthetic-only local aggregate contracts; no filesystem or runtime fixtures."""
import json
import unittest

from taiko_bot.recommendation_pilot.local_cohort_r172 import LocalCohortIndex, weighted_quantile

CHART = 'song:1:course:4'
OTHER = 'song:2:course:5'


def player(account, score=900000, rating=10, charts=None, **extra):
    return dict(accountId=account, rating=rating, charts=charts if charts is not None else [
        dict(canonicalChartId=CHART, score=score, fullCombo=True)], **extra)


class LocalCohortTests(unittest.TestCase):
    def query(self, players, **kw):
        return LocalCohortIndex(iter(players)).query(
            CHART, owner_id='owner-secret', rating_center=10, **kw)

    def test_empirical_quantiles_do_not_interpolate_and_respect_weights(self):
        pairs = [(100, 1), (200, 3), (300, 1)]
        self.assertEqual([weighted_quantile(pairs, p) for p in (0, .25, .5, .75, 1)],
                         [100, 200, 200, 200, 300])
        self.assertEqual(weighted_quantile([], .5), None)
        self.assertEqual(weighted_quantile([(s, w*8) for s, w in pairs], .5), 200)

    def test_invalid_weights_and_probabilities_are_not_silently_accepted(self):
        for pairs, p in [([(1, 0)], .5), ([(1, -1)], .5), ([(1, float('nan'))], .5),
                         ([(1, 1)], -1), ([(1, 1)], 1.1), ([(True, 1)], .5)]:
            with self.assertRaises(ValueError):
                weighted_quantile(pairs, p)

    def test_bulk_evidence_equals_point_distributions(self):
        people = [player(str(i), 800000 + i * 1000, 8 + i / 20) for i in range(100)]
        for center in (8.5, 10, 14):
            args = dict(owner_id="38", rating_center=center)
            index = LocalCohortIndex(people)
            one = index.query(CHART, **args)['conditioned']
            many = index.conditioned_scores(**args)[CHART]
            self.assertEqual(many['playerCount'], one['distinctPlayerCount'])
            for key in ('q25','q50','q75','effectiveSampleSize','grade'):
                self.assertEqual(many[key], one[key])

    def test_owner_excluded_and_peers_never_exported(self):
        index = LocalCohortIndex([player('owner-secret', 999999), player('peer-secret', 800000)])
        result = index.query(CHART, owner_id='owner-secret', rating_center=10)
        self.assertEqual(result['overall']['q50'], 800000)
        self.assertEqual(result['overall']['eligiblePlayerCount'], 1)
        serialized = json.dumps([result, index.summary()])
        self.assertNotIn('owner-secret', serialized)
        self.assertNotIn('peer-secret', serialized)

    def test_duplicate_account_rejected_without_guessing_latest(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate account'):
            LocalCohortIndex([player('a'), player('a', 950000)])

    def test_identical_chart_duplicates_collapse_conflicts_isolate_pair(self):
        chart = dict(canonicalChartId=CHART, score=900000)
        other = dict(canonicalChartId=OTHER, score=750000)
        index = LocalCohortIndex([
            player('a', charts=[chart, chart]),
            player('b', charts=[chart, dict(chart, score=900001), other]),
        ])
        self.assertEqual(index.query(CHART, owner_id='owner', rating_center=10)
                         ['overall']['distinctPlayerCount'], 1)
        self.assertIn(OTHER, index.chart_ids)
        self.assertEqual(index.summary()['normalizationCounts'],
                         dict(identicalChartDuplicatesCollapsed=1, conflictingAccountChartsExcluded=1))

    def test_missing_zero_noninteger_and_invalid_chart_do_not_become_scores(self):
        result = self.query([player('a', score=None), player('b', score=0),
                             player('c', score=900000.5), player('d', charts=[]),
                             player('e', charts=[dict(canonicalChartId='unknown', score=900000)])])
        self.assertEqual(result['overall']['eligiblePlayerCount'], 5)
        self.assertEqual(result['overall']['distinctPlayerCount'], 0)
        self.assertIsNone(result['overall']['q50'])
        self.assertEqual(result['conditioned']['status'], 'unavailable')

    def test_kernel_is_exclusive_and_overall_includes_missing_rating(self):
        result = self.query([player('a', 800000, 9), player('b', 900000, 10),
                             player('c', 1000000, 11), player('d', 700000, None)])
        self.assertEqual(result['overall']['distinctPlayerCount'], 4)
        self.assertEqual(result['conditioned']['distinctPlayerCount'], 1)
        self.assertEqual(result['conditioned']['q50'], 900000)
        self.assertEqual(result['conditioned']['effectiveSampleSize'], 1)

    def test_ess_matches_actual_weights_and_coverage_denominator(self):
        result = self.query([player('a', 800000, 10), player('b', 900000, 10.5),
                             player('c', charts=[])])
        dist = result['conditioned']
        self.assertAlmostEqual(dist['effectiveSampleSize'], 1.75**2 / (1 + .75**2))
        self.assertEqual(dist['eligiblePlayerCount'], 3)
        self.assertAlmostEqual(dist['coverage'], 2/3)

    def test_crowns_keep_unknown_separate_from_false(self):
        result = self.query([player('a', charts=[dict(canonicalChartId=CHART, score=900000,
                             fullCombo=False, dondafulCombo=None, clear=True)]), player('b')])
        crowns = result['overall']['crowns']
        self.assertEqual(crowns['FC'], dict(observedPlayerCount=2, achievedPlayerCount=1))
        self.assertEqual(crowns['DF'], dict(observedPlayerCount=0, achievedPlayerCount=0))
        self.assertEqual(crowns['Clear']['observedPlayerCount'], 1)

    def test_exact_empirical_positions_distinguish_ties_from_probability(self):
        result = self.query([player('a', 800000), player('b', 900000), player('c', 900000)],
                            pb=900000, target=950000)
        pos = result['conditioned']['currentPosition']
        self.assertAlmostEqual(pos['empiricalShareBelow'], 1/3)
        self.assertEqual(pos['empiricalShareAtOrBelow'], 1)
        self.assertIsNone(pos['successProbability'])
        self.assertIsNone(pos['percentile'])
        self.assertEqual(result['conditioned']['targetPosition']['band'], 'above_q75')

    def test_small_samples_descriptive_only_and_no_ready_now_claim(self):
        result = self.query([player(str(i)) for i in range(4)])
        self.assertEqual(result['conditioned']['status'], 'available')
        self.assertFalse(result['conditioned']['rankingEligible'])
        result = self.query([player(str(i)) for i in range(5)])
        self.assertEqual(result['conditioned']['grade'], 'Limited')
        self.assertTrue(result['conditioned']['rankingEligible'])
        self.assertNotIn('readyNow', result)

    def test_leave_chart_out_requires_explicit_official_ratings(self):
        result = self.query([player('a')], owner_rating_excluding_chart=9.5)
        sensitivity = result['leaveChartOutSensitivity']
        self.assertEqual(sensitivity['status'], 'unavailable')
        result = self.query([player('a', ratingExcludingChart={CHART: 9.5}),
                             player('b', ratingExcludingChartDefault=10),
                             player('c', ratingExcludingChartDefault='unchanged')],
                            owner_rating_excluding_chart=9.5)
        sensitivity = result['leaveChartOutSensitivity']
        self.assertEqual(sensitivity['availablePeerRatingCount'], 3)
        self.assertEqual(sensitivity['distribution']['distinctPlayerCount'], 3)
        self.assertEqual(result['conditioned']['effectiveSampleSize'], 3)
        self.assertLess(sensitivity['distribution']['effectiveSampleSize'], 3)

    def test_primary_stable_across_sensitivity_queries_and_player_order(self):
        players = [player(str(i), 800000+i*100, 9.5+i*.1) for i in range(10)]
        first = self.query(players)
        second = self.query(list(reversed(players)), owner_rating_excluding_chart=9)
        self.assertEqual(first['conditioned'], second['conditioned'])

    def test_empty_index_and_invalid_query(self):
        index = LocalCohortIndex([])
        self.assertEqual(index.summary()['accountChartCount'], 0)
        self.assertEqual(index.query(CHART, owner_id='a', rating_center=10)
                         ['overall']['status'], 'unavailable')
        for kwargs in [dict(canonical_chart_id='fake', rating_center=10),
                       dict(canonical_chart_id=CHART, rating_center=float('nan'))]:
            with self.assertRaises(ValueError):
                index.query(owner_id='a', **kwargs)


if __name__ == '__main__':
    unittest.main()
