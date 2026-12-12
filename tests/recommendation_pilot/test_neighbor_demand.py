"""Check both the results and the amount of explanation work done on each query."""
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex
from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RhythmProfile
from test_nearest_equivalence import baseline, bits


def rows(size):
    return [dict(canonicalChartId=f'chart:{i:03}', familyId=str(i),
                 features={'a': i // 2, 'b': i // 2}, residual=i, adjustedResidual=i / 100)
            for i in range(size)]


class NeighborDemand(unittest.TestCase):
    def test_only_explain_missing_rows_after_limit_and_inclusive_radius(self):
        target = dict(familyId='new', features={'a': 0, 'b': 0})
        scale = {'a': 1, 'b': 1}
        for size in (30, 80):
            data = rows(size)
            index = NeighborIndex(data, scale)
            reference = baseline.NeighborIndex(data, scale)
            with self.subTest(size=size), \
                    patch.object(index, '_chosen', wraps=index._chosen) as choose, \
                    patch.object(index, '_explain_many', wraps=index._explain_many) as many, \
                    patch.object(index, '_explain', wraps=index._explain) as one:
                for limit, radius, work in ((0, None, 0), (24, -1, 0), (24, 0, 2), (5, 2, 5),
                                            (24, 2, 6), (1, None, 6), (24, None, 24),
                                            (48, None, min(size, 48)), (24, 0, min(size, 48))):
                    expected = reference.nearest(target, limit)
                    if radius is not None:
                        expected = [item for item in expected if item[0] <= radius]
                    actual = index.nearest(target, limit, radius=radius)
                    self.assertEqual(bits(actual), bits(expected))
                    if actual:
                        actual[0][2].clear()
                    self.assertEqual(one.call_count + sum(len(c.args[1]) for c in many.call_args_list), work)
                self.assertEqual(choose.call_count, 1)
                self.assertEqual(len(index.cache), 1)
                self.assertEqual(bits(index.nearest(target, 60, radius=1)), bits(reference.nearest(target, 4)))
                self.assertEqual(bits(index.nearest(target, 48)), bits(reference.nearest(target, 48)))
                self.assertEqual(choose.call_count, 2)

    def test_deferred_scalar_explanation_uses_original_numeric_types_on_cache_hit(self):
        data = rows(1)
        data[0]['features']['a'] = 2**60 + 1
        scale = {'a': 1, 'b': 1}
        index = NeighborIndex(data, scale)
        reference = baseline.NeighborIndex(data, scale)
        for value, limit in [(2**60, 0), (float(2**60), 1)]:
            target = dict(familyId='new', features={'a': value, 'b': 0})
            self.assertEqual(bits(index.nearest(target, limit)), bits(reference.nearest(target, limit)))

    def test_rhythm_filters_both_roles_before_explaining(self):
        target = dict(canonicalChartId='query', familyId='0', features={'a': 0})
        profile = RhythmProfile.__new__(RhythmProfile)
        profile.rhythm = {'query': dict(eligibleForProfile=True, features={'b': 0})}
        profile.radius = 1
        profile.train_index = NeighborIndex(rows(60), {'a': 1, 'b': 1})
        profile.audit_index = NeighborIndex(rows(20), {'a': 1, 'b': 1})
        with patch.object(profile, 'association', return_value={}), \
                patch.object(profile.train_index, '_explain_many',
                             wraps=profile.train_index._explain_many) as many, \
                patch.object(profile.audit_index, '_explain', wraps=profile.audit_index._explain) as one:
            result = profile.match(target)
        self.assertEqual([(m['role'], m['familyId']) for m in result['matches']],
                         [(role, str(i)) for role in ('fit', 'audit') for i in (1, 2, 3)])
        self.assertEqual(len(many.call_args.args[1]), 3)
        self.assertEqual(one.call_count, 3)
