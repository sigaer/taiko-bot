"""Review sampling invariants; no real-player fixtures or production reads."""
from copy import deepcopy
import unittest
from real_owner_review import select_cases, capture, legacy_exclusions


class RealReviewTests(unittest.TestCase):
    def test_sampling_preserves_rows_ranks_and_requires_current_authority(self):
        rows = [dict(song_id=i,level=4,score=None if i%2 else 100,target_score=200+i) for i in range(1,31)]
        charts = {f'{i}:4':dict(chartId=f'song:{i}:course:4',songId=f'song:{i}',
            exists=True,policies={'cn_current_playable':{'eligible':i!=30}}) for i in range(1,31)}
        before = deepcopy(rows)
        chosen = select_cases({'score':rows,'duplicate-mode':rows},dict(charts=charts),limit=25)
        self.assertEqual(len(chosen),25)
        self.assertEqual(len({item[3]['chartId'] for item in chosen}),25)
        self.assertEqual(rows,before)
        self.assertNotIn(30,[item[2]['song_id'] for item in chosen])
        for mode,rank,row,chart in chosen:
            self.assertEqual(row,rows[rank-1])
        self.assertTrue(any(x[2]['score'] is None for x in chosen))
        self.assertTrue(any(x[2]['score'] is not None for x in chosen))

    def test_no_filling_with_unverified_charts(self):
        rows=[dict(song_id=1,level=4,score=100,target_score=200)]
        self.assertEqual(select_cases({'score':rows},dict(charts={}),25),[])

    def test_legacy_hints_only_suppress_never_reuse_labels(self):
        from types import SimpleNamespace
        reviews = [SimpleNamespace(case_id='general-pb-181-5',reviewed=True),
                   SimpleNamespace(case_id='reach-123-4-custom-993280',reviewed=True),
                   SimpleNamespace(case_id='fixed-01',reviewed=True),
                   SimpleNamespace(case_id='score-999-4',reviewed=False)]
        excluded, unresolved = legacy_exclusions(reviews, {'181':182})
        self.assertEqual(excluded,{181,182,123})
        self.assertEqual(unresolved,['fixed-01'])

    def test_capture_refuses_pending_without_reader_or_recovery(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            (base/'lock').touch()
            (base/'pending.json').write_text('{}')
            store=SimpleNamespace(base=base)
            with self.assertRaisesRegex(ValueError,'pending'):
                capture(store)
            self.assertTrue((base/'pending.json').exists())
