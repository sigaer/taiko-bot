"""Bounded replay preparation: unchanged entry quotas and read-only audit guard."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
import os
import json
import tempfile
import unittest

from scripts.recommendation_pilot.evaluate_r17 import baseline_models, install_guard, write_json_private


class ReplayPreparationTests(unittest.TestCase):
    def test_private_json_stream_is_exclusive_and_owner_readable_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'derived.json'
            payload = {'derived': [{'value': i} for i in range(20)], 'label': '合成验证'}
            write_json_private(path, payload)
            self.assertEqual(json.loads(path.read_text()), payload)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_json_private(path, {'replacement': True})
            self.assertEqual(json.loads(path.read_text()), payload)

    def test_baseline_calls_original_quotas_and_preserves_targets_and_inputs(self):
        current = dict(songs=[dict(song_no=1, level=4, high_score=800000),
                              dict(song_no=1, level=4, high_score=820000)])
        six_rows = [dict(song_id=1, level=4, score='generator-placeholder', title='Synthetic one'),
                    dict(song_id=2, level=4, score='generator-placeholder', title='Synthetic unplayed')]
        target_rows = [dict(song_id=1, level=4, score=820000, target_score=970000,
                            target_key='goku', recommend_likelihood=12.5)]
        crown_rows = [dict(song_id=2, level=4, score=None, target_score=None,
                           target_key='full_combo', is_unplayed=True)]
        original = deepcopy((current, six_rows, target_rows, crown_rows))
        calc = SimpleNamespace(build_all_stats_from_records=Mock(return_value=('stats', 'songs', 'table')),
                               recommend_songs=Mock(return_value=six_rows))
        targets = SimpleNamespace(RATING_PATH='current-rating',
            compute_target_recommendations_from_userdata=Mock(side_effect=[
                SimpleNamespace(rows=target_rows), SimpleNamespace(rows=crown_rows)]))
        result = baseline_models(current, ['six:rating', 'six:stamina', 'goku', 'full_combo'],
                                 calculator=calc, targets=targets)
        calc.build_all_stats_from_records.assert_called_once_with(current['songs'], json_path='current-rating')
        self.assertEqual(calc.recommend_songs.call_args_list, [
            call('stats', 'songs', 'table', best_key='rating', limit=20),
            call('stats', 'songs', 'table', best_key='stamina', limit=20)])
        self.assertEqual(targets.compute_target_recommendations_from_userdata.call_args_list,
                         [call(current, 'goku'), call(current, 'full_combo')])
        self.assertEqual(result['six:rating'][0]['score'], 820000)
        self.assertIsNone(result['six:rating'][1]['score'])
        self.assertEqual(result['goku'], target_rows)
        self.assertEqual(result['full_combo'], crown_rows)
        self.assertEqual((current, six_rows, target_rows, crown_rows), original)
        result['six:rating'][0]['title'] = 'changed result'
        self.assertEqual(six_rows[0]['title'], 'Synthetic one')
        self.assertEqual(result['six:stamina'][0]['title'], 'Synthetic one')

    def test_score_lookup_is_course_specific_and_does_not_fill_unknown_with_zero(self):
        current = dict(songs=[dict(song_no='1', level='4', high_score='810000'),
            dict(song_no=1, level=5, high_score=930000), dict(song_no='bad', level=4, high_score=999999),
            dict(song_no=2, level=4, high_score=None)])
        rows = [dict(song_id=1, level=4), dict(song_id=1, level=5), dict(song_id=2, level=4)]
        calc = SimpleNamespace(build_all_stats_from_records=Mock(return_value=([], {}, [])),
                               recommend_songs=Mock(return_value=rows))
        result = baseline_models(current, ['six:rating'], calculator=calc,
                                 targets=SimpleNamespace(RATING_PATH='current-rating'))
        self.assertEqual([r['score'] for r in result['six:rating']], [810000, 930000, None])
        self.assertEqual(rows, [dict(song_id=1, level=4), dict(song_id=1, level=5), dict(song_id=2, level=4)])

    def guard(self):
        with patch('scripts.recommendation_pilot.evaluate_r17.sys.addaudithook') as add:
            install_guard(Path('/var/tmp/synthetic-r17-business'), 'authorized-player')
        add.assert_called_once()
        return add.call_args.args[0]

    def test_guard_rejects_other_players_business_mutations_and_external_access(self):
        guard = self.guard(); base = '/var/tmp/synthetic-r17-business'
        denied = [
            ('open', (base+'/userdata/other/scores.json', 'r', 0)),
            ('open', (base+'/userdata/.taiko-publications/other/current', 'rb', 0)),
            ('open', (base+'/songs/catalog.json', 'w', os.O_WRONLY|os.O_CREAT)),
            ('open', (base+'/userdata/authorized-player/scores.json', None, os.O_RDWR)),
            ('os.remove', (base+'/songs/catalog.json', -1)),
            ('os.mkdir', (base+'/new', 0o700, -1)),
            ('os.rename', ('/var/tmp/synthetic-other', base+'/songs/catalog.json', -1, -1)),
            ('os.rename', (base+'/songs/catalog.json', '/var/tmp/synthetic-other', -1, -1)),
            ('sqlite3.connect', ('/var/tmp/synthetic.db',)),
            ('socket.connect', (None, ('example.invalid', 443))),
            ('socket.getaddrinfo', ('example.invalid', 443, 0, 0, 0)),
            ('subprocess.Popen', ('ignored', [], None, None)),
        ]
        for event, values in denied:
            with self.subTest(event=event, values=values):
                with self.assertRaises(PermissionError):
                    guard(event, values)

    def test_guard_allows_authorized_read_and_private_derived_output_only(self):
        guard = self.guard(); base = '/var/tmp/synthetic-r17-business'
        allowed = [
            ('open', (base+'/userdata/authorized-player/scores.json', 'rb', 0)),
            ('open', (base+'/userdata/.taiko-publications/authorized-player/current', 'rb', 0)),
            ('open', (base+'/songs/catalog.json', 'r', 0)),
            ('open', ('/var/tmp/synthetic-r17-derived/comparison.json', 'w', os.O_WRONLY|os.O_CREAT)),
            ('os.mkdir', ('/var/tmp/synthetic-r17-derived', 0o700, -1)),
        ]
        for event, values in allowed:
            with self.subTest(event=event, values=values):
                guard(event, values)
