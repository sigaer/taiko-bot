"""Collection totals distinguish positive evidence from absent history."""
import unittest

from taiko_bot.makina.legacy_metrics import METRICS, summarize
from taiko_bot.portfolio.outcomes import SCORE_FIELDS


def payload(rows, source='wahlap'):
    return dict(_meta=dict(source=source), songs=rows)


def row(song=1, course=4, **fields):
    return dict(song_no=song, level=course, **fields)


class LegacyMetricsTests(unittest.TestCase):
    def summary(self, rows, **kwargs):
        return summarize(payload(rows), {1, 2, 3}, **kwargs)

    def test_courses_remain_distinct_songs_deduplicate(self):
        result = self.summary([row(course=c, high_score=900000) for c in range(1, 6)])
        self.assertEqual(result['metrics']['charts'], 5)
        self.assertEqual(result['metrics']['songs'], 1)
        self.assertEqual(result['courses'], dict.fromkeys(map(str, range(1, 6)), 1))
        self.assertEqual(result['coverage']['charts'], 'lower_bound')
        self.assertIsNone(result['metrics']['clear'])

    def test_alias_collision_excludes_whole_chart(self):
        result = self.summary([row(99, high_score=800000), row(1, high_score=900000),
                               row(2, high_score=500000)], aliases={99: 1})
        self.assertEqual(result['metrics']['charts'], 1)
        self.assertEqual(result['issues']['duplicate_charts'], 1)
        self.assertEqual(self.summary([row(high_score=1), row(high_score=1)])['coverage']['charts'], 'unavailable')

    def test_duplicate_preserved_by_native_projection_is_excluded(self):
        result = self.summary([row(high_score=900000)], ambiguous_charts={'song:1:course:4'})
        self.assertIsNone(result['metrics']['charts'])

    def test_bad_identity_course_and_boolean_are_not_integer_records(self):
        rows = [row(0, high_score=1), row(4000, high_score=1), row(1.1, high_score=1),
                row(True, high_score=1), row(course=6, high_score=1), row(course='4.0', high_score=1),
                row('one', high_score=1), row(course=0, high_score=1)]
        result = self.summary(rows)
        self.assertEqual(result['issues']['invalid_identity'], 8)
        self.assertTrue(all(v is None for v in result['metrics'].values()))

    def test_empty_placeholders_and_all_zero_defaults_do_not_count_as_played(self):
        result = self.summary([row(), row(2, high_score=0), row(3, high_score=True)])
        self.assertIsNone(result['metrics']['charts'])
        self.assertEqual(result['issues']['unconfirmed_record'], 3)
        self.assertEqual(self.summary([])['coverage'], dict.fromkeys(METRICS, 'unavailable'))

    def test_positive_higher_crowns_confirm_lower_without_invented_zero(self):
        result = self.summary([row(full_combo_cnt='1'), row(2, dondaful_combo_cnt=2)])
        self.assertEqual(result['metrics'], dict(charts=2, songs=2, clear=2, fc=2, df=1))
        self.assertEqual(set(result['coverage'].values()), {'lower_bound'})

    def test_invalid_crown_does_not_mask_independent_score_record(self):
        result = self.summary([row(high_score=900000, full_combo_cnt=-2)])
        self.assertEqual(result['metrics']['charts'], 1)
        self.assertIsNone(result['metrics']['fc'])

    def test_inconsistent_native_record_and_crown_counters(self):
        result = self.summary([row(high_score=900000, stage_cnt=0),
                               row(2, high_score=800000, stage_cnt=1, full_combo_cnt=2)])
        self.assertEqual(result['metrics']['charts'], 1)
        self.assertIsNone(result['metrics']['fc'])
        self.assertEqual(result['issues']['inconsistent_record'], 1)
        self.assertEqual(result['issues']['inconsistent_crowns'], 1)

    def test_hiroba_icon_must_agree_with_positive_counters(self):
        rows = [row(stage_cnt=4, full_combo_cnt=2, _hiroba_crown='gold'),
                row(2, stage_cnt=4, full_combo_cnt=1, _hiroba_crown='silver'),
                row(3, stage_cnt=4, dondaful_combo_cnt=1)]
        result = summarize(payload(rows, 'hiroba'), {1, 2, 3})
        self.assertEqual(result['metrics'], dict(charts=3, songs=3, clear=1, fc=1, df=None))
        self.assertEqual(result['issues']['unconfirmed_source_crown'], 2)

    def test_complete_is_metric_scoped_and_requires_external_attestation(self):
        rows = [row(high_score=900000, full_combo_cnt=1)]
        result = self.summary(rows, completeness=METRICS)
        self.assertEqual(result['coverage'], dict(charts='complete', songs='complete',
            clear='complete', fc='complete', df='unavailable'))
        explicit = self.summary([row(**dict.fromkeys(SCORE_FIELDS, 0))], completeness=METRICS)
        self.assertEqual(explicit['metrics'], dict.fromkeys(METRICS, 0))
        self.assertEqual(set(explicit['coverage'].values()), {'complete'})
        claimed = payload(rows)
        claimed['_meta']['complete'] = True
        self.assertEqual(summarize(claimed, {1})['coverage']['charts'], 'lower_bound')

    def test_manual_source_cannot_assert_complete(self):
        result = summarize(payload([row(high_score=900000)], 'manual'), {1}, completeness=METRICS)
        self.assertEqual(result['coverage']['charts'], 'lower_bound')

    def test_bad_scope_never_becomes_complete(self):
        result = self.summary([row(high_score=1), row(99, high_score=2)], completeness=METRICS)
        self.assertEqual(result['coverage']['charts'], 'lower_bound')
        self.assertTrue(all(state != 'complete' for state in result['coverage'].values()))
