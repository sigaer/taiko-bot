from copy import deepcopy
import unittest

from taiko_bot.recommendation_pilot.composition_r16 import compose_candidates


def row(song, *, course=4, tier=0, eligible=True, **extra):
    return dict(song_id=song, level=course,
                qualityR16=dict(tier=tier, eligible=eligible), **extra)


class CompositionR16Tests(unittest.TestCase):
    def test_full_pool_before_limit_and_stable_known_diversity(self):
        rows = [row(i, star=10, targetDimension='stamina') for i in range(1, 22)]
        rows.append(row(22, course=3, star=8, targetDimension='accuracy'))
        result = compose_candidates(rows, limit=3)
        self.assertEqual([item['song_id'] for item in result['rows']], [1, 22, 2])
        self.assertEqual(result['audit']['selections'][1]['originalRank'], 22)
        self.assertEqual(result, compose_candidates(rows, limit=3))
        self.assertEqual(result['audit']['unknownCoverage']['targetDimension'], 0)

    def test_quality_tiers_never_overridden_by_diversity(self):
        rows = [row(1, tier=1, course=3), row(2, tier=0), row(3, tier=0),
                row(4, tier=0, eligible=False, course=2)]
        result = compose_candidates(rows, limit=2)
        self.assertEqual([item['song_id'] for item in result['rows']], [2, 3])
        self.assertEqual(result['audit']['skipped'][-1]['reason'], 'QUALITY_INELIGIBLE')

    def test_family_and_chart_deduplication_can_leave_short_list(self):
        rows = [row(1), row(1, course=5), row(1), row(2, familyId='series'),
                row(3, familyId='series')]
        result = compose_candidates(rows)
        self.assertEqual([item['song_id'] for item in result['rows']], [1, 2])
        self.assertEqual([item['reason'] for item in result['audit']['skipped']],
                         ['FAMILY_ALREADY_SELECTED', 'DUPLICATE_CHART', 'FAMILY_ALREADY_SELECTED'])

    def test_explicit_metadata_authority_and_dimension_ties(self):
        rows = [row(1), row(2), row(3)]
        metadata = {f'song:{i}:course:4': dict(star=9, targetDimension=dimension)
                    for i, dimension in [(1, 'stamina'), (2, 'stamina'), (3, 'accuracy')]}
        result = compose_candidates(rows, metadata_by_chart=metadata)
        self.assertEqual([item['song_id'] for item in result['rows']], [1, 3, 2])
        self.assertEqual(result['audit']['coverage']['star'], [dict(value=9, count=3)])

    def test_unknown_metadata_has_no_novelty_credit_or_inferred_type(self):
        rows = [row(1, star=10, targetDimension='stamina'),
                row(2, bpm=300, targetDimension='unknown'), row(3, star=8, targetDimension='accuracy')]
        result = compose_candidates(rows)
        self.assertEqual([item['song_id'] for item in result['rows']], [1, 3, 2])
        self.assertEqual(result['audit']['unknownCoverage']['star'], 1)
        self.assertEqual(result['audit']['unknownCoverage']['targetDimension'], 1)
        self.assertFalse(any(item['value'] == 'unknown' for values in
                            result['audit']['coverage'].values() for item in values))

    def test_input_and_actionability_not_changed(self):
        rows = [row(1, actionability={'readiness': 'not_actionable'})]
        before = deepcopy(rows)
        result = compose_candidates(rows)
        self.assertEqual(rows, before)
        self.assertEqual(result['rows'], before)
        result['rows'][0]['actionability']['readiness'] = 'ready_now'
        self.assertEqual(rows, before)
        self.assertFalse(result['audit']['actionabilityChanged'])

    def test_unknown_quality_excluded_zero_limit_and_invalid_limits(self):
        rows = [dict(song_id=1, level=4), row(2, tier=True), row(3, eligible=False)]
        self.assertEqual(compose_candidates(rows)['rows'], [])
        self.assertEqual(compose_candidates([row(4)], limit=0)['rows'], [])
        for limit in (-1, 21, True, 1.5):
            with self.assertRaises(ValueError):
                compose_candidates([], limit=limit)

    def test_alias_titles_do_not_create_invented_family(self):
        rows = [row(1, title='Same title'), row(2, title='Same title')]
        self.assertEqual(len(compose_candidates(rows)['rows']), 2)


if __name__ == '__main__':
    unittest.main()
