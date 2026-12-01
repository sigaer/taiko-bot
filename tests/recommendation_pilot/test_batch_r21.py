"""Transactional batch scenarios using a private scratch directory and synthetic records."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import json
import sqlite3
from collections import Counter

from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.contracts import QUOTAS


def action(module, song, readiness=None):
    cid = f'song:{song}:course:4'
    return dict(module=module, chart_id=cid, actionId=f'{module}-{song}',
                title=str(song), family=str(song), course=4, stars=9, kind=module + '_goal',
                currentScore=900000, status='已通关', goal='全连 FC',
                lifecycle=dict(field='high_score', threshold=950000), target=950000,
                evidence=dict(details={'private': True}, b4=dict(actionability=dict(readiness=readiness))
                              if readiness else {}))


def material():
    return dict(catalogRevision='c1', cohortRevision='co1', coreVersion='1', modelVersions={'test': '1'},
                scoringAssumption={'roll': 20},
                candidatePool=[action(m, n) for m in QUOTAS for n in range(1, 53)])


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
            self.assertEqual(batch['activeActions'], first['activeActions'])
            self.assertEqual(Counter(a['module'] for a in batch['displayActions']), dict.fromkeys(QUOTAS, 4))
            blocks.append({a['family'] for a in batch['displayActions']})
            self.assertEqual(len(blocks[-1]), 16)
        self.assertFalse(blocks[0] & blocks[1] or blocks[1] & blocks[2] or blocks[0] & blocks[2])
        self.assertEqual(len({e['sourceId'] for e in reopened.events()}), 2)
        for action in first['activeActions']:
            self.assertEqual(reopened.detail(first['batchId'], action['actionId']), action['evidence'])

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
        self.assertEqual(out['activeActions'], first['activeActions'])
        self.assertEqual(len(out['displayActions']), 2)
        self.assertEqual({a['actionId'] for a in out['displayActions']} &
                         {a['actionId'] for a in first['displayActions']}, {'pb-7'})

    def test_flag_stretch_cap_survives_rotation(self):
        support = material()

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
            shown = [a for a in batch['displayActions'] if a['module'] == 'flag']
            self.assertEqual(len(shown), 4)
            self.assertLessEqual(sum(a['evidence']['details']['flagChallengeFit']['band'] == 'Stretch'
                                     for a in shown), 2)

    def test_easy_flag_prefix_can_use_only_admitted_reserves(self):
        support = material()
        flags = [action('flag', n, 'ready_now' if n < 10 else 'reasonable_stretch') for n in range(13)]
        for n, flag in enumerate(flags):
            flag['stars'] = 8 if n < 10 else 10
            flag['evidence']['details']['flagChallengeFit'] = {'band': 'Comfort' if n < 10 else 'Stretch'}
        flags[-1]['evidence']['b4']['actionability']['readiness'] = 'insufficient'
        support['candidatePool'] = flags
        batch = self.store.query('pub1', 'fp1', self.original, lambda: support)
        self.assertEqual([a['stars'] for a in batch['activeActions']], [8] * 10)
        shown = batch['displayActions']
        self.assertEqual(Counter(a['stars'] for a in shown), {8: 2, 10: 2})
        self.assertNotIn(flags[-1], shown)
        self.assertTrue(all(a in flags for a in shown))

    def test_publication_delivery_rotation_and_isolation(self):
        unwatched = BatchStore(self.root, '8')
        self.assertIsNone(unwatched.query('pub2', 'fp2', {}, self.no_build, operation='publication'))
        self.assertFalse(self.root.exists())
        b = self.query(sequence=1)
        self.assertRaises(ValueError, self.store.deliver, b['batchId'], ['crown-1'])
        self.store.deliver(b['batchId'], ['pb-1', 'pb-3'])
        self.store.deliver(b['batchId'], ['pb-1'])
        self.query(operation='rotate', sequence=1)
        c = self.store.query('pub2', 'fp2', score(960000), material, operation='publication', sequence=2)
        self.assertNotEqual(c['batchId'], b['batchId'])
        events = self.store.events(b['batchId'])
        self.assertCountEqual([e['actionId'] for e in events if e['eventType'] == 'GoalAchieved'], ['pb-1'])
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
        self.assertEqual(b['batchId'], c['batchId'])
        self.assertEqual(c['cohortRevision'], 'co1')
        self.assertEqual(c['displayActions'], b['displayActions'])
        self.assertEqual([e['eventType'] for e in self.store.events()], ['RecommendationDelivered'])
        next_batch = self.store.query('pub2', 'fp2', self.original, changed)
        self.assertEqual(next_batch['cohortRevision'], 'updated')
        self.assertNotEqual(b['batchId'], next_batch['batchId'])

    def test_upgrade_active_r21_batch_preserves_receipts_and_goals(self):
        old = self.query()
        state = dict(index=2, activeIds=old['rotationState']['activeIds'], invalidated=[], lastSelected={})
        state['assignedIds'] = state['activeIds']
        with sqlite3.connect(self.store.path) as db:
            db.execute('UPDATE batches SET state=?', (json.dumps(state),))
        self.store.deliver(old['batchId'], ['pb-9'])
        eligible = {a['chart_id'] for a in old['candidatePool']}
        visitor = self.store.current_display('pub1', 'fp1', eligible)
        upgraded = self.store.query('pub1', 'fp1', self.original, self.no_build)
        self.assertEqual(upgraded['batchId'], old['batchId'])
        self.assertEqual(upgraded['activeActions'], old['activeActions'])
        self.assertEqual(visitor.action_ids, tuple(a['actionId'] for a in upgraded['displayActions']))
        self.assertEqual(len(visitor.action_ids), 16)
        self.assertEqual([e['actionId'] for e in self.store.events()], ['pb-9'])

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
