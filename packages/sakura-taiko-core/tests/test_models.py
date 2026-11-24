import dataclasses
import unittest
from sakura_taiko_core.models import Player, V2SongData, V2RatingResult, RatingResult

class ModelTests(unittest.TestCase):
    def test_player_identity_is_distinct_from_external_identity(self):
        player=Player('viewer-1','binding-9',{'namespace':'wahlap','id':'external-7'})
        self.assertEqual(player.external_identity['id'],'external-7')
        self.assertNotEqual(player.user_id,player.external_identity['id'])
        with self.assertRaises(dataclasses.FrozenInstanceError): player.user_id='2'

    def test_v2_chart_and_output_preserve_legacy_field_layout(self):
        self.assertEqual([f.name for f in dataclasses.fields(V2SongData)],
            ['song_id','level','title','total_notes','sub_constant_1','main_constant','sub_constant_2','stamina','handspeed','burst','complex','rhythm'])
        self.assertEqual([f.name for f in dataclasses.fields(V2RatingResult)],
            ['song_id','level','song_name','high_score','accuracy','bad_rate','AI_rating','stamina_rt','handspeed_rt','burst_rt','complex_rt','rhythm_rt','accuracy_rt'])
        self.assertIn('high_score',[f.name for f in dataclasses.fields(RatingResult)])
