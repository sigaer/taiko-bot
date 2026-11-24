import dataclasses
from datetime import date
import json
from pathlib import Path
import unittest
from sakura_taiko_core.chart.roll import compute_rating_roll_breakdown, compute_rating_roll_capacity
from sakura_taiko_core.models.calculation import SongStats, RatingResult
from sakura_taiko_core.recommendation import candidates, center, client, target_score, support

FIX=Path(__file__).parent/'fixtures'

class RecommendationTests(unittest.TestCase):
    def test_candidate_selection_scoring_and_order_match_both_legacy_profiles(self):
        data=json.loads((FIX/'recommendation-candidates.json').read_text())
        defaults={int(k):v for k,v in data['defaultIds'].items()}
        table=candidates.build_const_table(data['config']['const_table']['const_to_score'])
        # Legacy [] encoded no restriction. None is the reviewed replacement;
        # the fixture's numerical/sort/identity oracles remain unchanged.
        for case in data['cases']:
            with self.subTest(profile=case['profile'],dim=case['dimension'],limit=case['limit']):
                stats=[SongStats(**row) for row in data['statsByProfile'][case['profile']]]
                actual=candidates.recommend_songs(stats,data['config']['songs'],table,case['dimension'],case['limit'],default_ids=defaults,cn_available_chart_keys={tuple(row) for row in case['cn']} if case['cn'] else None,on_shelf_song_ids=set(case['shelf']) if case['shelf'] else None)
                self.assertEqual(actual,case['expected'])
        stats,_,_=candidates.build_all_stats_from_records(data['records'],data['config'],default_ids=defaults)
        self.assertEqual([dataclasses.asdict(v) for v in stats],data['statsByProfile']['center'])
        self.assertEqual(candidates.recommend_songs([],data['config']['songs'],table),[])

    def test_target_rows_and_scores_preserve_center_and_client_strategies(self):
        data=json.loads((FIX/'recommendation-targets.json').read_text())
        profile=center.UserProfile(**data['centerProfile'])
        today=date.fromisoformat(data['today'])
        for case in data['profileCases']:
            results=[RatingResult(**row) for row in case['results']]
            actual=center.build_user_profile(results,{(100,4):data['profileBestEntry']},[data['chart']],{(100,4):data['feature']})
            self.assertEqual(dataclasses.asdict(actual),case['centerExpected'])
            self.assertEqual(client.build_user_profile(results),case['clientExpected'])
        for case in data['cases']:
            with self.subTest(target=case['target'],age=case['age']):
                target=case['target']
                func=center._build_full_combo_row if target=='full_combo' else center._build_dondaful_row if target=='dondaful' else center._build_score_target_row
                kwargs=dict(chart=data['chart'],entry=case['entry'],profile=profile,feature=data['feature'],const_table=data['table'])
                if target in center.SCORE_TARGETS:kwargs.update(target_key=target,roll_speed_ips=25,today=today)
                self.assertEqual(func(**kwargs),case['centerExpected'])
                rating_row={'score':8,'combo':1000,'复合处理':40,'平均密度':40,'瞬间密度':40,'叩き分け':40,'BPM变化':0}
                self.assertEqual(client._candidate_dimensions(data['chart'],rating_row,data['table'],target),case['clientDims'])
                self.assertEqual(client._build_row(data['chart'],'10',case['entry'],case['clientDims'],data['clientProfile'],target),case['clientExpected'])
                if case['entry']: self.assertEqual(support.entry_age_days(case['entry'],today=today),case['age'])

    def test_roll_special_balloon_and_target_tolerance_parity(self):
        data=json.loads((FIX/'recommendation-targets.json').read_text())
        for case in data['rollCases']:
            with self.subTest(id=case['chart']['id'],speed=case['speed'],score=case['score']):
                self.assertEqual(dataclasses.asdict(compute_rating_roll_breakdown(case['chart'],case['speed'])),case['rollExpected'])
                self.assertEqual(dataclasses.asdict(compute_rating_roll_capacity(case['chart'])),case['capacityExpected'])
                tolerance=target_score.score_target_tolerance(case['chart'],case['score'],case['speed'])
                self.assertEqual(tolerance,case['toleranceExpected'])
                self.assertEqual(target_score.target_score_required_dims(chart=case['chart'],feature=data['feature'],target_score=case['score'],tolerance=tolerance,const_table=data['table']),case['dimsExpected'])
