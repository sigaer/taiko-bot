import sqlite3
import json
import tempfile
import unittest
from taiko_bot.recommendation_pilot.feedback import FeedbackStore, CHOICES
from taiko_bot.recommendation_pilot.bot import parse_request, render
from taiko_bot.recommendation_pilot.evaluation import metrics, review_queue, interest_metrics
from fixtures import model_rows


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = FeedbackStore(self.temp.name)
        self.token = self.store.create('actor', 'principal', model_rows(), model='M0', mode='综合', revision='test', now=100)

    def test_identity_expiry_and_bounds(self):
        for actor, principal, index, now in [('other', 'principal', 1, 101), ('actor', 'other', 1, 101),
                                              ('actor', 'principal', 0, 101), ('actor', 'principal', 1, 1900)]:
            with self.assertRaises(ValueError): self.store.record(actor, principal, self.token, index, '想试试', now=now)

    def test_feedback_categories_idempotence_and_privacy(self):
        for choice in CHOICES:
            for _ in range(2): self.store.record('actor', 'principal', self.token, 1, choice, now=101)
        with sqlite3.connect(self.store.path) as db:
            events = db.execute('SELECT category,choice,context FROM events').fetchall()
        self.assertEqual(len(events), 4)
        self.assertTrue(all(json.loads(row[2])['effectiveModel'] == 'M0' for row in events))
        self.assertIn(('target', '目标太低'), [(r[0], r[1]) for r in events])
        self.assertNotIn('actor', str(events)); self.assertNotIn('800000', str(events))
        self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)

    def test_reject_arbitrary_feedback(self):
        with self.assertRaises(ValueError): self.store.record('actor', 'principal', self.token, 1, '../../secret', now=101)

    def test_bot_modes_and_text(self):
        for command in ['M0 综合', 'M1 冲分 紫雅', 'M2 皇冠 DF', 'M3 专项 体力', 'M0 自由探索']:
            request = parse_request('试点 ' + command)
            text = render(model_rows(), request, token='token')
            self.assertIn('PB：800000', text); self.assertIn('推荐歌曲 反馈 token', text)
        with self.assertRaises(ValueError): parse_request('试点 M9 综合')

    def test_pagination_preserves_global_feedback_indices(self):
        rows = [dict(model_rows()[0], song_id=i, title=f'Page song {i}') for i in range(1, 13)]
        request = parse_request('试点 M2 冲分 紫雅 第2页')
        text = render(rows, request, token='session')
        self.assertIn('6. Page song 6', text)
        self.assertIn('10. Page song 10', text)
        self.assertNotIn('11. Page song 11', text)
        self.assertEqual(len(rows), 12)


class EvaluationTests(unittest.TestCase):
    rows = [dict(canonicalChartId='a', type='score'), dict(canonicalChartId='b', type='crown')]
    def test_metrics_known_values(self):
        result = metrics(self.rows, predictions={'a': 12, 'b': 8}, score_labels={'a': 10, 'b': 5},
                         relevance={'a': 3, 'b': 1}, eligible_ids={'a','b'}, eligible_types={'score','crown'}, k=2)
        self.assertEqual(result['MAE'], 2.5); self.assertEqual(result['MedianAE'], 2.5)
        self.assertEqual(result['PrecisionAtK'], 1); self.assertEqual(result['NDCGAtK'], 1)
        self.assertEqual(result['TypeCoverage'], 1)

    def test_missing_labels_not_zero_and_targets_not_predictions(self):
        result = metrics(self.rows, predictions={}, score_labels={}, relevance={}, eligible_ids={'a','b'}, eligible_types={'score','crown'})
        for key in ('MAE', 'MedianAE', 'PrecisionAtK', 'NDCGAtK'): self.assertIsNone(result[key])
        self.assertEqual(result['scoreLabelCount'], 0)

    def test_review_reuse_and_interest_not_acceptance(self):
        cases = [dict(snapshot='s1', output='m0'), dict(snapshot='s2', output='m0')]
        queue = review_queue(cases, [])
        reviews = [dict(caseKey=queue[0]['caseKey'], judgment='already reviewed')]
        next_queue = review_queue(cases + cases, reviews)
        self.assertEqual([x['status'] for x in next_queue], ['reused', 'pending'])
        report = interest_metrics(10, [dict(itemKey='a', choice='想试试')])
        self.assertEqual(report['expressedInterestRate'], .1); self.assertIsNone(report['actualAcceptanceRate'])
