"""Compare the optimization to the immutable pre-NumPy-ordering index, not itself."""
from hashlib import sha256
import importlib.util
from pathlib import Path
import random
import struct
import unittest

from taiko_bot.recommendation_pilot.intelligence_r19 import scales
from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex


M0_PATH = Path(__file__).with_name('neighbor_index_m0.py')
spec = importlib.util.spec_from_file_location('taiko_bot.recommendation_pilot._nearest_m0', M0_PATH)
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)


def bits(result):
    return [(struct.pack('<d', distance), id(row), [(name, struct.pack('<d', value)) for name, value in diffs])
            for distance, row, diffs in result]


class NearestEquivalence(unittest.TestCase):
    def assert_queries(self, rows, scale, targets):
        expected, actual = baseline.NeighborIndex(rows, scale), NeighborIndex(rows, scale)
        for target in targets:
            for limit in (0, 1, 12, 24, 48, 60, 24):
                with self.subTest(rows=len(rows), features=len(scale), limit=limit):
                    self.assertEqual(bits(expected.nearest(target, limit)), bits(actual.nearest(target, limit)))
        return expected, actual

    def test_empty_scales_sparse_features_and_empty_pools_keep_empty_result(self):
        for count in (0, 1, 31, 32, 40):
            for feature_count in (0, 1, 2):
                names = [f'f{i}' for i in range(feature_count)]
                rows = [dict(canonicalChartId=str(i), familyId=str(i), features={name: i for name in names})
                        for i in range(count)]
                scale = {name: 1 for name in names}
                target = dict(familyId='new', features={name: 0 for name in names})
                self.assert_queries(rows, scale, [target, dict(familyId='new', features={})])

    def test_frozen_snapshot_is_unchanged(self):
        # Exact source at 14d889f875add6c905ebe338649a9f5ddc7a439b.
        self.assertEqual(sha256(M0_PATH.read_bytes()).hexdigest(),
                         '630bdbbbcda3d015ea392a1b2b4ad204e44357a4d35f9899417f73121081b460')

    def test_seeded_ties_aliases_missing_values_and_integer_boundaries_are_bit_exact(self):
        for seed in range(80):
            rng = random.Random(seed)
            names = [f'f{i}' for i in range(rng.choice((0, 1, 2, 10, 37)))]
            count = rng.choice((0, 1, 31, 32, 40, 100, 240))
            def value():
                if seed % 3 == 0:
                    return rng.choice((None, True, 'unknown', float('nan'), float('inf'), -0.0, 0, 1, 2, 3))
                if seed % 3 == 1:
                    return rng.choice((None, rng.randint(-20, 20), rng.uniform(-100, 100)))
                return rng.choice((None, -(2**52), 2**52, 2**52-1, -(2**52)-1, 2**60+1))
            rows = [dict(canonicalChartId=f'song:{rng.randrange(30)}:course:{rng.randint(1,5)}',
                         familyId=f'family:{rng.randrange(5 if seed%2 else 100)}',
                         features={name: value() for name in names}) for _ in range(count)]
            scale = scales(rows, names)
            targets = rows[:3] + [dict(familyId='fresh', features={name: value() for name in names}),
                                  dict(familyId='fresh', features={})]
            self.assert_queries(rows, scale, targets)

    def test_incomparable_ids_retain_legacy_per_distance_ordering(self):
        rows = [dict(canonicalChartId=i if i%2 else str(i), familyId=str(i),
                     features={'a':float(i), 'b':float(i)}) for i in range(40)]
        self.assert_queries(rows, {'a':1, 'b':1}, [dict(familyId='new', features={'a':-1.,'b':-1.})])

    def test_overflow_nan_distance_and_missing_explanations_match_frozen_index(self):
        rows = [dict(canonicalChartId=str(i), familyId=str(i%17), features={
            'a':1e308 if i%2 else -1e308, 'b':float(i), 'c':None if i%3 else 1e-308}) for i in range(40)]
        targets = [dict(familyId='new', features={'a':-1e308,'b':5.,'c':1e308}),
                   dict(familyId='new', features={'a':0.,'b':5.})]
        for scale in ({'a':1.,'b':1e-308,'c':1.}, {'a':float('inf'),'b':float('inf'),'c':1.}):
            self.assert_queries(rows, scale, targets)

    def test_cache_eviction_and_caller_explanation_edits_match_frozen_index(self):
        rows = [dict(canonicalChartId=str(i), familyId=str(i),
                     features={'a':float(i), 'b':float(i%7)}) for i in range(100)]
        target = dict(familyId='new', features={'a':10., 'b':2.})
        expected, actual = self.assert_queries(rows, {'a':10., 'b':2.}, [target])
        result = actual.nearest(target)
        result[0][2].clear()
        self.assertEqual(bits(actual.nearest(target)), bits(expected.nearest(target)))
        for i in range(actual.CACHE_LIMIT+10):
            query = dict(target, familyId=f'fresh:{i}')
            self.assertEqual(bits(actual.nearest(query)), bits(expected.nearest(query)))
        self.assertLessEqual(len(actual.cache), actual.CACHE_LIMIT)


if __name__ == '__main__':
    unittest.main()
