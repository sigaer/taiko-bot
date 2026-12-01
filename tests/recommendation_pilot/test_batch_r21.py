"""Transactional batch scenarios using a private scratch directory and synthetic records."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.contracts import QUOTAS


def action(module, song, readiness=None):
    cid = f'song:{song}:course:4'
    return dict(module=module, chart_id=cid, actionId=f'{module}-{song}',
                title=str(song), family=str(song), course=4, stars=9, kind=module + '_goal',
                lifecycle=dict(field='high_score', threshold=950000), target=950000,
                evidence=dict(details={'private': True}, b4=dict(actionability=dict(readiness=readiness))
                              if readiness else {}))


def material():
    return dict(catalogRevision='c1', cohortRevision='co1', coreVersion='1', modelVersions={'test': '1'},
                scoringAssumption={'roll': 20},
                candidatePool=[action(m, n) for m in QUOTAS for n in range(1, 31)])


def score(value):
    return dict(_meta=dict(source='wahlap', source_account='7'),
                songs=[dict(song_no=1, level=4, high_score=value, stage_cnt=3)])


class BatchTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name) / 'private'
        self.store = BatchStore(self.root, '7')
        self.original = score(900000)

    def query(self, **opts):
        return self.store.query('pub1', 'fp1', self.original, material, **opts)

    @staticmethod
    def no_build():
        raise AssertionError('rebuilt frozen batch')

    def test_frozen_queries_rotation_and_recent_slate(self):
        first = self.query()
        reopened = BatchStore(self.root, '7')
        check = lambda op: reopened.query('pub1', 'fp1', self.original, self.no_build, operation=op)
        self.assertEqual(check('query'), first)
        second, third = check('rotate'), check('rotate')
        blocks = []
        for batch in (first, second, third):
            self.assertEqual(batch['batchId'], first['batchId'])
            self.assertEqual(batch['candidatePool'], first['candidatePool'])
            self.assertFalse(any(batch['shortfalls'].values()))
            self.assertEqual(len(batch['activeActions']), 32)
            self.assertTrue(all(a in first['candidatePool'] for a in batch['activeActions']))
            blocks.append({a['chart_id'] for a in batch['activeActions']})
        self.assertFalse(blocks[0] & blocks[1] or blocks[1] & blocks[2] or blocks[0] & blocks[2])
        self.assertEqual(len({e['sourceId'] for e in reopened.events()}), 2)
        self.assertEqual(reopened.detail(first['batchId'], 'pb-1'), first['activeActions'][0]['evidence'])

    def test_competing_creations_compute_once(self):
        calls = []
        def build():
            calls.append(1)
            return material()
        def create(n):
            return self.store.query('pub1', 'fp1', self.original, build)['batchId']
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(create, range(4)))
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(calls, [1])

    def test_scarcity_and_readiness(self):
        m = material()
        m['candidatePool'] = [action('pb', n, 'ready_now' if n == 7 else 'reasonable_stretch')
                              for n in range(1, 8)]
        first = self.store.query('pub1', 'fp1', self.original, lambda: m)
        self.assertEqual(first['shortfalls']['pb'], 8)
        out = self.query(operation='rotate')
        self.assertEqual(sum(out['shortfalls'].values()), 32)
        self.assertFalse(out['activeActions'])

    def test_flag_stretch_cap_survives_rotation(self):
        support = material()
        support['candidatePool'].extend(action('flag', n) for n in range(31, 41))
        flags = [a for a in support['candidatePool'] if a['module'] == 'flag']
        for index, a in enumerate(flags):
            band = 'Stretch' if index % 2 == 0 else 'Growth'
            a['evidence']['details']['flagChallengeFit'] = dict(band=band)
        for op in ('query', 'rotate'):
            batch = self.store.query('pub1', 'fp1', self.original, lambda: support, operation=op)
            selected = [a for a in batch['activeActions'] if a['module'] == 'flag']
            self.assertLessEqual(sum(a['evidence']['details']['flagChallengeFit']['band'] == 'Stretch'
                                     for a in selected), 2)
            self.assertEqual(len(selected), 10)

    def test_publication_delivery_rotation_and_isolation(self):
        unwatched = BatchStore(self.root, '8')
        self.assertIsNone(unwatched.query('pub2', 'fp2', {}, self.no_build, operation='publication'))
        self.assertFalse(self.root.exists())
        b = self.query(sequence=1)
        self.store.deliver(b['batchId'], ['pb-1', 'crown-1'])
        self.store.deliver(b['batchId'], ['pb-1'])
        self.query(operation='rotate', sequence=1)
        c = self.store.query('pub2', 'fp2', score(960000), material, operation='publication', sequence=2)
        self.assertNotEqual(c['batchId'], b['batchId'])
        events = self.store.events(b['batchId'])
        self.assertCountEqual([e['actionId'] for e in events if e['eventType'] == 'GoalAchieved'], ['pb-1', 'crown-1'])
        self.assertEqual(len([e for e in events if e['eventType'] == 'RecommendationDelivered']), 2)
        self.store.query('pub2', 'fp2', score(960000), self.no_build, operation='publication', sequence=2)
        self.assertEqual(events, self.store.events(b['batchId']))
        self.assertEqual(list(BatchStore.enrolled(self.root)), ['7'])
        self.assertFalse(unwatched.exists())
        self.assertEqual(self.store.cursor(), (2, 'pub2'))
        with self.assertRaisesRegex(ValueError, 'superseded'):
            self.query(sequence=1)
        with self.assertRaisesRegex(ValueError, 'superseded'):
            self.store.query('old-unseen', 'old', {}, self.no_build, sequence=0)
        self.store.deliver(b['batchId'], ['pb-2'])
        self.assertEqual(self.store.events()[-1]['payload']['reason'], 'expired_before_delivery')

    def test_explicit_refresh_retry_and_revoked_access(self):
        b = self.query()
        self.store.deliver(b['batchId'], ['pb-1'])
        def changed():
            m = material()
            m['cohortRevision'] = 'updated'
            return m
        with self.assertRaisesRegex(AssertionError, 'rebuilt'):
            self.store.query('pub1', 'fp1', self.original, self.no_build, operation='refresh')
        self.assertEqual([e['eventType'] for e in self.store.events()], ['RecommendationDelivered'])
        calls = []
        def verify():
            calls.append(1)
            if len(calls) == 2:
                raise PermissionError
        with self.assertRaises(PermissionError):
            self.store.query('pub2', 'fp2', self.original, changed, verify=verify)
        self.assertEqual(self.store.cursor(), (None, 'pub1'))
        c = self.store.query('pub1', 'fp1', self.original, changed, operation='refresh')
        self.assertNotEqual(b['batchId'], c['batchId'])
        self.assertEqual(c['cohortRevision'], 'updated')
        self.assertEqual(self.store.events(b['batchId'])[-1]['eventType'], 'GoalSuperseded')

    def test_delisted_chart_removed_without_refilling_or_rewriting_goals(self):
        b = self.query()
        self.store.deliver(b['batchId'], ['pb-1'])
        eligible = {a['chart_id'] for a in b['candidatePool']} - {'song:1:course:4'}
        c = self.query(eligible=eligible)
        self.assertEqual(c['activeActions'], [a for a in b['activeActions'] if a['chart_id'] in eligible])
        self.assertEqual(c['candidatePool'], b['candidatePool'])
        self.assertEqual(self.store.events()[-1]['payload']['reason'], 'chart_delisted')
        self.assertEqual(self.query()['activeActions'], c['activeActions'])
        self.assertRaises(ValueError, self.store.deliver, b['batchId'], ['pb-30'])


if __name__ == '__main__':
    unittest.main()
