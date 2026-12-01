from types import SimpleNamespace
import unittest

from taiko_bot.recommendation_pilot.candidate_pool_r15 import build_pools


class PoolTests(unittest.TestCase):
    def test_recall_uses_catalog_count_without_changing_generators_or_crowns(self):
        calls = []
        def recommendations(*args, **kw):
            calls.append(('six', kw))
            return [{'song_id': 1, 'level': 4}]
        def targets(current, mode, **kw):
            calls.append((mode, kw))
            return SimpleNamespace(rows=[{'song_id': 2, 'level': 4, 'target_score': 900000}])
        calc = SimpleNamespace(build_all_stats_from_records=lambda *a, **k: ([], {str(i): {} for i in range(80)}, []),
                               recommend_songs=recommendations)
        provider = SimpleNamespace(RATING_PATH='synthetic', SCORELINE_PATH='synthetic', SONG_DATA_PATH='synthetic',
            _load_candidate_charts=lambda *a: [{}]*90, compute_target_recommendations_from_userdata=targets)
        current = {'songs': [{'song_no': 1, 'level': 4, 'high_score': 800000}]}
        result = build_pools(current, ['six:stamina', 'goku', 'full_combo'], calculator=calc, targets=provider)
        self.assertEqual(calls, [('six', {'best_key': 'stamina', 'limit': 80}), ('goku', {'limit': 90}), ('full_combo', {})])
        self.assertEqual(result['six:stamina'][0]['score'], 800000)
        self.assertEqual(result['goku'][0]['target_score'], 900000)
        self.assertEqual(result['full_combo'][0]['target_key'], 'full_combo')


if __name__ == '__main__': unittest.main()
