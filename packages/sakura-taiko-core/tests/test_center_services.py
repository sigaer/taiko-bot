import dataclasses
from datetime import date
import json
from pathlib import Path
import unittest
from sakura_taiko_core.recommendation import estimator, center, selection
from sakura_taiko_core.chart import identity, availability, progress_catalog, position, matching, scoreline_dataset, scoreline_lookup
from sakura_taiko_core.score import scoreline, points, dojo
from sakura_taiko_core.recommendation import catalog_inputs
from sakura_taiko_core.parser import chart_analysis, v2_dataset, tja_mapping, title_catalog

FIX=Path(__file__).parent/'fixtures'
def normalized(value):
    if dataclasses.is_dataclass(value):return normalized(dataclasses.asdict(value))
    if isinstance(value,dict):return {':'.join(map(str,k)) if isinstance(k,tuple) else str(k):normalized(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [normalized(v) for v in value]
    if isinstance(value,set):return sorted(normalized(v) for v in value)
    return value

class CenterServiceTests(unittest.TestCase):
    def test_dojo_score_normalization_preserves_missing_zero_and_grade_inputs(self):
        d=json.loads((FIX/'center-services.json').read_text())
        for case in d['dojoCases']:
            names={int(k):v for k,v in case['gradeNames'].items()}
            self.assertEqual(dojo.normalize_dojo_scores(case['payload'],grade_names=names),case['expected'])
            self.assertEqual(normalized(dojo.build_dojo_score_map(case['payload'],grade_names=names)),case['mapExpected'])

    def test_dataset_build_lookup_candidate_inputs_and_base_score_parity(self):
        d=json.loads((FIX/'center-services.json').read_text());case=d['scorelineDataset']
        merged,matched=scoreline_dataset.build_scoreline_dataset(case['scoreRows'],case['songRows'],case['streamRows'])
        self.assertEqual(merged,case['mergedExpected']);self.assertEqual(matched,case['matched']);self.assertEqual(len(merged),case['count'])
        by_id,by_title=scoreline_dataset.build_chart_index(merged)
        for query in case['queries']:
            context=dict(by_id=by_id,by_title=by_title,group_ids=query['groups'],default_id=query['defaultId'])
            self.assertEqual(scoreline_dataset.get_scoreline_entry(query['id'],query['level'],query['title'],**context),query['expected'])
            self.assertEqual(scoreline_dataset.available_levels_for_song(query['id'],query['title'],**context),query['levelsExpected'])
        case=d['catalogInputs'];_,groups_by_id,groups_by_title=identity.build_group_maps(case['songs'])
        self.assertEqual(normalized(catalog_inputs.rating_features(case['rating'])),case['ratingFeaturesExpected'])
        self.assertEqual(normalized(catalog_inputs.rating_features_by_title_level(case['rating'])),case['ratingTitlesExpected'])
        self.assertEqual(normalized(catalog_inputs.song_title_keys(case['songs'])),case['titleKeysExpected'])
        self.assertEqual(normalized(catalog_inputs.song_star_map(case['songs'])),case['starsExpected'])
        self.assertEqual(catalog_inputs.candidate_charts(case['charts'],cn_available_keys=None,on_shelf_ids=None,groups_by_id=groups_by_id,groups_by_title=groups_by_title),case['candidatesExpected'])
        context=dict(groups_by_id=groups_by_id,groups_by_title=groups_by_title)
        case=d['customLookup'];by_id,by_title=scoreline_lookup.build_chart_lookup(case['rows'])
        for query in case['queries']:
            self.assertEqual(scoreline_lookup.resolve_chart(query['id'],query['level'],query['title'],by_id=by_id,by_title=by_title,
                group_ids=identity.group_ids_for_query(song_id=query['id'],title=query['title'],**context),
                default_id=identity.default_song_id_for_query(query['id'],title=query['title'],**context)),query['expected'])
        for case in d['scorePointCases']:
            self.assertEqual(points.compute_score_from_points(case['initial'],case['good'],case['ok'],case['pound']),case['expected'])

    def test_matching_title_catalog_and_tja_mapping_match_legacy(self):
        d=json.loads((FIX/'center-services.json').read_text())
        for case in d['mappingCases']:
            if 'error' in case:
                with self.assertRaises(ValueError) as exc:tja_mapping.normalize_song_tja_mapping(case['payload'])
                self.assertEqual(str(exc.exception),case['error'])
            else:self.assertEqual(normalized(tja_mapping.normalize_song_tja_mapping(case['payload'])),case['expected'])
        case=d['titleCatalog']
        serialized=title_catalog._serialize_title_catalog(case['rows'])
        self.assertEqual(serialized,case['serialized'])
        self.assertEqual(title_catalog._deserialize_title_catalog(serialized),serialized['titles'])
        self.assertEqual(normalized(title_catalog.build_title_rarity_lookup(case['rows'])),case['lookup'])
        candidates=[];parsed_by_path={}
        for case in d['matching']['candidates']:
            meta,sections=chart_analysis.parse_tja_multi(case['text'])
            parsed=chart_analysis.TjaFileData(path=case['path'],meta=meta,sections=sections);parsed_by_path[case['path']]=parsed
            candidate=matching.build_candidate_summary(case['path'],case['relative'],parsed)
            self.assertEqual(normalized(candidate),case['expected']);candidates.append(candidate)
        indexes=matching.build_candidate_indexes(candidates)
        for case in d['matching']['cases']:
            candidate,debug=matching.select_candidate(case['song'],candidates,*indexes,override_path=case['override'])
            self.assertEqual(candidate.path if candidate else None,case['candidatePath'])
            self.assertEqual(debug,case['debug'])
            if candidate:
                parsed=parsed_by_path[candidate.path]
                records=[chart_analysis.analyze_section(parsed.meta,s) for s in parsed.sections]
                self.assertEqual(normalized(matching.build_song_records(case['song'],records)),case['records'])

    def test_estimates_and_target_reach_match_old_center(self):
        d=json.loads((FIX/'center-services.json').read_text());today=date.fromisoformat(d['today'])
        features={tuple(r['key']):r['value'] for r in d['features']};titles={int(k):v for k,v in d['titles'].items()}
        charts={(c['id'],c['level']):c for c in d['charts']};user=center.UserProfile(**d['userProfile'])
        for case in d['estimatorCases']:
            with self.subTest(count=case['count']):
                best={tuple(r['key']):r['value'] for r in d['best'][:case['count']]}
                samples=estimator._build_history_samples(best,titles,features,{},d['table'],chart_by_key=charts,default_ids={},today=today)
                self.assertEqual(normalized(samples),case['samplesExpected'])
                profile=estimator.ScoreEstimatorProfile(user_profile=user,stable_profile=user,pb_profile=user,best_map=best,title_keys_by_id=titles,features_by_key=features,features_by_title_level={},const_table=d['table'],samples=samples,chart_by_key=charts,default_ids={})
                for estimate in case['estimates']:
                    self.assertEqual(normalized(estimator._estimate_with_profile(profile,*estimate['key'],today=today)),estimate['expected'])
                candidates=[{'chart':c,'feature':features[(c['id'],c['level'])],'entry':best.get((c['id'],c['level'])),'targets':c['rating_scores']} for c in d['charts'][-6:]]
                self.assertEqual(normalized(estimator.estimate_target_reach_batch(profile,candidates,today=today)),case['reachExpected'])
                self.assertEqual(normalized(estimator.forecast_chart_performance_batch(profile,candidates,today=today)),case['forecastExpected'])

    def test_scoreline_computation_and_request_contract_parity(self):
        d=json.loads((FIX/'center-services.json').read_text())
        for case in d['scorelineCases']:
            self.assertEqual(scoreline.compute_scoreline_result(case['chart'],case['target'],case['speed']),case['expected'])
        for case in d['scorelineRequests']:
            if 'error' in case:
                with self.assertRaises(ValueError) as exc:scoreline.parse_scoreline_request(case['text'])
                self.assertEqual(str(exc.exception),case['error'])
            else:self.assertEqual(normalized(scoreline.parse_scoreline_request(case['text'])),case['expected'])

    def test_target_candidate_filters_and_ranked_rows_match_old_orchestration(self):
        d=json.loads((FIX/'center-services.json').read_text())
        features={tuple(r['key']):r['value'] for r in d['features']};titles={int(k):v for k,v in d['titles'].items()}
        charts=d['charts'];best={tuple(r['key']):r['value'] for r in d['best']};user=center.UserProfile(**d['userProfile'])
        stars={(c['id'],c['level']):'9' if c['id']%2 else '10' for c in charts}
        played={(titles[key[0]],key[1]) for key in best}
        reaches={tuple(map(int,key.split(':'))):{target:estimator.TargetReachEstimate(**value) for target,value in targets.items()} for key,targets in d['estimatorCases'][-1]['reachExpected'].items()}
        # The old orchestration evaluates all eligible candidates, not only the
        # six used by the estimator smoke above; build the corresponding context.
        samples=estimator._build_history_samples(best,titles,features,{},d['table'],chart_by_key={(c['id'],c['level']):c for c in charts},default_ids={},today=date.fromisoformat(d['today']))
        profile=estimator.ScoreEstimatorProfile(user_profile=user,stable_profile=user,pb_profile=user,best_map=best,title_keys_by_id=titles,features_by_key=features,features_by_title_level={},const_table=d['table'],samples=samples,chart_by_key={(c['id'],c['level']):c for c in charts},default_ids={})
        for case in d['selectionCases']:
            with self.subTest(target=case['target'],star=case['star'],limit=case['limit']):
                reaches={}
                if case['target'] in center.SCORE_TARGETS:
                    candidates=selection.build_reach_candidates(charts,best,stars,titles,played,features,{},case['target'],case['star'])
                    self.assertEqual(normalized(candidates),case['reachCandidatesExpected'])
                    reaches=estimator.estimate_target_reach_batch(profile,candidates,today=date.fromisoformat(d['today']))
                rows,count=selection.select_target_rows(charts,best,stars,titles,played,features,{},d['table'],user,reaches,case['target'],case['star'],case['limit'])
                self.assertEqual(rows,case['rowsExpected']);self.assertEqual(count,case['countExpected'])

    def test_duplicate_identity_and_catalog_availability_match_old_rules(self):
        d=json.loads((FIX/'center-services.json').read_text())
        self.assertEqual(normalized(identity.build_group_maps(d['identityRows'])),d['identityExpected'])
        # Raw/shelf fixture encodes the retired authority contract. Preserve its
        # inputs as negative controls: none can authorize CN without a projection.
        for case in d['availabilityCases']:
            self.assertEqual(availability.cn_available_chart_keys(case['merged'],case['raw']),set())
            self.assertEqual(availability.on_shelf_song_ids(case['merged']),set())
        projected=[dict(id=42,shelf_status=1,level_4=0,catalog={'cnRelease':'LISTED','cnCurrentPlayable':[4]})]
        self.assertEqual(availability.cn_available_chart_keys(projected,[]),{(42,4)})
        self.assertEqual(availability.on_shelf_song_ids(projected),{42})
        case=d['progressCatalog'];index={int(k):v for k,v in case['index'].items()}
        catalog=progress_catalog.ProgressCatalogInputs(song_index=index,active_song_ids=set(case['activeIds']),rating_entries=case['rating'],static_progress_map=case['static'],cn_available_chart_keys={tuple(row) for row in case['available']})
        for query in case['queries']:
            actual=getattr(progress_catalog,query['name'])(*query['args'],catalog=catalog)
            self.assertEqual(normalized(sorted(actual) if isinstance(actual,set) else actual),query['expected'])
        pos_catalog=position.build_song_catalog(list(index.values()))
        for query in d['positions']:
            self.assertEqual(normalized(position.get_song_position_by_id(query['id'],catalog=pos_catalog)),query['expected'])

    def test_chart_analysis_and_v2_csv_parser_parity(self):
        d=json.loads((FIX/'center-services.json').read_text())
        for case in d['chartAnalysisCases']:
            meta,sections=chart_analysis.parse_tja_multi(case['text'])
            self.assertEqual(meta,case['meta']);self.assertEqual(normalized(sections),case['sections'])
            self.assertEqual([chart_analysis.analyze_section(meta,s) for s in sections],case['analysis'])
        case=d['v2Csv'];snapshot=v2_dataset.parse_v2_dataset_csv(case['text'],loaded_at_monotonic=case['loadedAt'])
        self.assertEqual(snapshot.revision,case['revision']);self.assertEqual(normalized(dict(snapshot.song_map)),case['charts'])
        with self.assertRaises(v2_dataset.V2DataSourceError):v2_dataset.parse_v2_dataset_csv('bad',loaded_at_monotonic=0)
