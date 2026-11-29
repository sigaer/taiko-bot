import unittest
from copy import deepcopy
from taiko_bot.recommendation_pilot.reverse_target_r14 import reverse_target


def cell(center,quantiles):
    return dict(status='available',allowedUses={'ranking':True},distribution=dict(
        canonicalChartId='song:1:course:4',chartRevision='synthetic-revision',ratingDefinition='synthetic-rating',
        observationWindow=['a','b'],scoreUnit='synthetic-score',sourceManifest='synthetic-source',
        ratingCenter=center,q25=quantiles[0],q50=quantiles[1],q75=quantiles[2]))


class ReverseTargetTests(unittest.TestCase):
    def query(self,cells,target=800000):
        return reverse_target(target,cells,canonical_chart_id='song:1:course:4')

    def test_single_center_cannot_become_achiever_rating(self):
        result=self.query([cell(10,[750000,800000,850000])])
        self.assertEqual(result['status'],'unavailable')
        self.assertIsNone(result['estimatedRatingMedian'])

    def test_bounded_inverse_is_estimated_and_not_achiever_distribution(self):
        cells=[cell(9,[650000,700000,750000]),cell(10,[750000,800000,850000]),cell(11,[850000,900000,950000])]
        before=deepcopy(cells);result=self.query(cells)
        self.assertEqual(result['status'],'estimated')
        self.assertEqual(result['estimatedRatingMedian'],10)
        self.assertEqual(result['estimatedRatingInterval'],[9.5,10.5])
        self.assertIsNone(result['actualAchieverRatingDistribution'])
        self.assertIsNone(result['uncertainty']['confidenceInterval'])
        self.assertEqual(before,cells)

    def test_no_extrapolation_nonmonotone_duplicate_or_unverified_grid(self):
        low=cell(9,[600000,650000,700000]);high=cell(10,[700000,750000,800000])
        for cells in ([low,high],[low,low],[high,cell(11,[600000,650000,700000])],
                      [dict(low,status='unavailable'),high],[low,cell(12,[850000,900000,950000])]):
            self.assertEqual(self.query(cells)['status'],'unavailable')

    def test_flat_median_and_different_chart_revision_are_unknown(self):
        a=cell(9,[700000,800000,900000]);b=cell(10,[750000,800000,950000])
        self.assertEqual(self.query([a,b])['status'],'unavailable')
        b['distribution']['q50']=850000;b['distribution']['chartRevision']='different'
        self.assertEqual(self.query([a,b])['status'],'unavailable')
        for item in (a,b):item['distribution'].pop('chartRevision')
        self.assertEqual(self.query([a,b])['status'],'unavailable')
