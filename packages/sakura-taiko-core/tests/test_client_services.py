import dataclasses
import json
from pathlib import Path
import unittest
from sakura_taiko_core.chart import visibility, identity, client_groups, progress_catalog, position
from sakura_taiko_core.parser import hiroba, client_dataset
from sakura_taiko_core.parser import hiroba_score
from sakura_taiko_core.score import calculation, client_scoreline
from sakura_taiko_core.recommendation import candidates, client, client_selection
from sakura_taiko_core.rating.v1 import build_const_table

def plain(value):
    if dataclasses.is_dataclass(value): value=dataclasses.asdict(value)
    if isinstance(value,dict):return {str(k):plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    if isinstance(value,set):return sorted(value)
    return value
def capture(function,*args,**kwargs):
    try:return {'value':plain(function(*args,**kwargs))}
    except ValueError as error:return {'error':str(error)}

class ClientServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads((Path(__file__).parent/'fixtures/client-services.json').read_text())
        cls.index={row['id']:row for row in cls.data['rows']}
        _,cls.by_id,cls.by_title=identity.build_group_maps(cls.data['rows'])
        cls.defaults={int(k):v for k,v in cls.data['defaultIds'].items()}
        cls.rating_defaults={sid:index for index,group in enumerate(cls.data['duplicateGroups']) for sid in group}
        ids=set(cls.index)|{int(row['id']) for row in cls.data['config']['songs'].values()}|{int(row['song_no']) for row in cls.data['records']}
        cls.visible={sid for sid in ids if visibility.is_song_id_publicly_visible(sid,song_index=cls.index)}
        cls.active={sid for sid in cls.index if sid in cls.visible}
        cls.table=build_const_table(cls.data['config']['const_table']['const_to_score'])

    def test_visibility_identity_and_rating_groups_preserve_client_policy(self):
        d=self.data
        for case in d['visibility']:
            self.assertEqual(visibility.is_song_publicly_visible(case['row']),case['expected'])
        for case in d['visibilityIds']:
            self.assertEqual(visibility.is_song_id_publicly_visible(case['id'],song_index=self.index),case['expected'])
        self.assertEqual(plain(client_groups.build_rating_duplicate_groups(d['rows'])),d['duplicateGroups'])
        self.assertEqual({sid:group.default_id for sid,group in self.by_id.items()},self.defaults)

    def test_client_rating_stats_and_recommendation_match_legacy_outputs(self):
        d=self.data
        for case in d['ratingCases']:
            result=calculation._compute_results_from_userdata_records(d['records'],d['config'],self.table,
                collapse_duplicate_versions=case['collapse'],duplicate_groups=d['duplicateGroups'],default_ids=self.rating_defaults,visible_song_ids=self.visible,identity_namespace='pair')
            self.assertEqual(plain(result),case['expected'])
        stats,_,_=candidates.build_all_stats_from_records(d['records'],d['config'],default_ids=self.rating_defaults,visible_song_ids=self.visible,profile='recommend-client-20261010',identity_namespace='pair')
        self.assertEqual(plain(stats),d['stats'])
        self.assertNotIn('accuracy',dataclasses.asdict(stats[0]))
        for case in d['recommendations']:
            self.assertEqual(candidates.recommend_songs(stats,d['config']['songs'],self.table,case['dimension'],7,
                default_ids=self.rating_defaults,visible_song_ids=self.visible,on_shelf_song_ids=self.active,identity_namespace='pair'),case['expected'])

    def test_hiroba_client_shapes_and_error_semantics_match_legacy(self):
        for case in self.data['hirobaCases']:
            self.assertEqual(capture(getattr(hiroba,case['function']),*case['args'],profile=hiroba.HIROBA_CLIENT_PROFILE),case['expected'])
        self.assertEqual(plain(list(client_dataset.v2_client_song_map(self.data['csvRows']).values())),self.data['csvExpected'])
        with self.assertRaises(ValueError):hiroba.parse_profile('<div></div>',profile='unknown')
        profile=hiroba.ClientHirobaProfile('synthetic')
        details=[hiroba.HirobaScoreDetail('2',4),None,hiroba.HirobaScoreDetail('3',4)]
        timestamps=['2026-01-02 03:04:05','2026-01-02 03:04:06']
        records=hiroba_score.build_userdata(profile,details,captured_at=timestamps)['songs']
        self.assertEqual([record['update_datetime'] for record in records],timestamps)
        with self.assertRaises(ValueError):hiroba_score.build_userdata(profile,details,captured_at=timestamps[:1])

    def test_client_scoreline_dataset_lookup_and_request_match_legacy(self):
        d=self.data
        rows,matched=client_scoreline.build_scoreline_dataset(d['scoreRows'],d['rollRows'],d['rows'])
        self.assertEqual(rows,d['scorelineDataset']);self.assertEqual(matched,d['scorelineMatched'])
        by_id,by_title=client_scoreline.build_chart_index(rows)
        for case in d['scorelineQueries']:
            self.assertEqual(client_scoreline.get_scoreline_entry(case['id'],case['level'],case['title'],by_id=by_id,by_title=by_title),case['expected'])
            self.assertEqual(client_scoreline.available_levels_for_song(case['id'],case['title'],by_id=by_id,by_title=by_title),case['levels'])
        for case in d['scorelineRequests']:
            self.assertEqual(capture(client_scoreline.parse_scoreline_request,case['text']),case['expected'])

    def test_progress_and_position_preserve_client_visibility(self):
        d=self.data
        catalog=progress_catalog.ProgressCatalogInputs(song_index=self.index,active_song_ids=self.active,
            rating_entries=list(d['config']['songs'].values()),static_progress_map=d['staticProgressMap'],profile='progress-client-20261010')
        for case in d['progressCases']:
            self.assertEqual(plain(getattr(progress_catalog,case['function'])(*case['args'],catalog=catalog)),case['expected'])
        position_catalog=position.build_song_catalog(d['rows'],profile='position-client-20261010')
        for case in d['positionCases']:
            self.assertEqual(plain(position.get_song_position_by_id(case['id'],catalog=position_catalog,profile='position-client-20261010')),case['expected'])

    def test_full_client_target_selection_matches_legacy(self):
        d=self.data
        results=calculation._compute_results_from_userdata_records(d['records'],d['config'],self.table,
            collapse_duplicate_versions=True,duplicate_groups=d['duplicateGroups'],default_ids=self.rating_defaults,visible_song_ids=self.visible,identity_namespace='pair')
        user_profile=client.build_user_profile(results)
        best_map=client_selection.build_best_entry_map(d['records'],groups_by_id=self.by_id,groups_by_title=self.by_title)
        for case in d['targetCases']:
            actual=client_selection.select_target_recommendations({'songs':d['records']},case['target'],star_filter=case['star'],user_profile=user_profile,
                best_map=best_map,song_maps=client_selection.build_song_maps(d['rows']),rating_lookup=client_selection.build_rating_lookup(d['config']),
                scoreline_rows=d['scorelineDataset'],groups_by_id=self.by_id,groups_by_title=self.by_title)
            self.assertEqual(plain(actual),case['expected'])
