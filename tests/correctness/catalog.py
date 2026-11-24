"""Loaded by the lead's synthetic runner, with shared chart/stats factories."""
import json
import tempfile
from sakura_taiko_core.chart import availability
from sakura_taiko_core.recommendation.catalog_inputs import candidate_charts
from sakura_taiko_core.chart.identity import DuplicateSongGroup

class CatalogAvailability(unittest.TestCase):
    def ordinary(self, config=None, **kwargs):
        return candidates.recommend_songs([stats(i) for i in range(1,21)], config or {str(i):chart(i) for i in range(1,26)}, [(10,10)], **kwargs)

    def test_official_projection_overrides_metadata_without_raw_fallback(self):
        rows=[dict(id=1,shelf_status=1,level_4=0,catalog={'cnRelease':'LISTED','cnCurrentPlayable':[4]}),
              dict(id=2,shelf_status=0,level_4=10,catalog={'cnRelease':'NOT_IN_CURRENT_CATALOG','cnCurrentPlayable':[]}),
              dict(id=3,shelf_status=0,level_4=9)]
        self.assertEqual(availability.cn_available_chart_keys(rows,[]),{(1,4)})
        self.assertEqual(availability.cn_available_chart_keys(rows,None),{(1,4)})
        self.assertEqual(availability.on_shelf_song_ids(rows),{1})

    def test_level_missing_zero_boolean_nonfinite(self):
        for value in [None,'',' ','-',0,'0',-1,False,True,'nan','inf',float('nan'),{},[]]:
            with self.subTest(value=value): self.assertFalse(availability.is_chart_level_available({'level_4':value},4))
        for value in [1,10,' 9 ',9.5]: self.assertTrue(availability.is_chart_level_available({'level_4':value},4))

    def test_all_dimensions_empty_masks_and_intersection(self):
        for basis in ORDINARY_BASES:
            with self.subTest(basis=basis):
                self.assertEqual(self.ordinary(best_key=recommendation_core_key(basis),cn_available_chart_keys=set()),[])
                self.assertEqual(self.ordinary(best_key=recommendation_core_key(basis),on_shelf_song_ids=set()),[])
                self.assertEqual(self.ordinary(best_key=recommendation_core_key(basis),cn_available_chart_keys={(21,4)},on_shelf_song_ids={22}),[])
                rows=self.ordinary(best_key=recommendation_core_key(basis),cn_available_chart_keys={(21,4),(22,4)},visible_song_ids=set(range(1,21))|{22})
                self.assertEqual({(r['song_id'],r['level']) for r in rows},{(22,4)})

    def test_non_cn_optional_filters_and_difficulty(self):
        self.assertTrue(self.ordinary())
        config={str(i):chart(i) for i in range(1,22)}
        config['ura']=chart(21,5)
        rows=self.ordinary(config,cn_available_chart_keys={(21,4)})
        self.assertEqual({(r['song_id'],r['level']) for r in rows},{(21,4)})
        rows=self.ordinary(config,cn_available_chart_keys={(21,4),(21,5)})
        self.assertEqual({(r['song_id'],r['level']) for r in rows},{(21,4),(21,5)})

    def test_current_available_identity_replaces_retired_played_alias(self):
        rows=candidates.recommend_songs([stats(i) for i in range(1,21)]+[stats(99,.1)],{str(i):chart(i) for i in range(1,22)},[(10,10)],default_ids={99:21,21:21},cn_available_chart_keys={(21,4)})
        self.assertEqual([(r['song_id'],r['is_unplayed']) for r in rows],[(21,False)])

    def test_invalid_duplicate_does_not_shadow_valid_candidate(self):
        config={str(i):chart(i) for i in range(1,22)}
        config['21']['平均密度']=0;config['21']['瞬间密度']=0
        config['31']=chart(31)
        rows=self.ordinary(config,best_key='stamina',default_ids={31:21,21:21},cn_available_chart_keys={(21,4),(31,4)})
        self.assertEqual([r['song_id'] for r in rows],[31])

    def test_target_filter_and_stable_identity_precedence(self):
        group1=DuplicateSongGroup('one',(21,31),21,'one')
        group2=DuplicateSongGroup('two',(22,),22,'two')
        rows=[dict(chart(21),title='same'),dict(chart(31),title='same'),dict(chart(22),title='same'),chart(21,5)]
        kwargs=dict(groups_by_id={21:group1,31:group1,22:group2},groups_by_title={})
        self.assertEqual(candidate_charts(rows,cn_available_keys=set(),on_shelf_ids=None,**kwargs),[])
        self.assertEqual(candidate_charts(rows,cn_available_keys=None,on_shelf_ids=set(),**kwargs),[])
        result=candidate_charts(rows,cn_available_keys={(21,4),(31,4),(22,4),(21,5)},on_shelf_ids={21,31,22},**kwargs)
        self.assertEqual([(r['id'],r['level']) for r in result],[(21,4),(22,4),(21,5)])

    def test_loader_fails_closed_without_snapshot_and_ignores_raw_metadata(self):
        import os
        from unittest.mock import patch
        from taiko_bot.catalog.availability import load_cn_available_chart_keys
        from taiko_bot.catalog.builder import build
        from taiko_bot.catalog.storage import install,activate
        from taiko_bot.catalog.reader import _load
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{'TAIKO_CATALOG_ROOT':str(Path(directory)/'catalog')}):
            root=Path(directory); merged=root/'songs/song_data.json';merged.parent.mkdir()
            merged.write_text('[{"id":21,"shelf_status":0,"level_4":10}]')
            with self.assertRaisesRegex(ValueError,'authority unavailable'): load_cn_available_chart_keys(merged)
            authority={'manifest':{'complete':True,'source':'https://wl-taiko.wahlap.net/api/user/all/songs','fetchedAt':'2026-11-24T00:00:00Z'},'sourceRevision':'fixture',
                'byId':{21:dict(id=21,**{f'level_{d}':9 if d==4 else 0 for d in range(1,6)})}}
            snapshot=build(authority,[dict(id=21,shelf_status=0,level_4=9,level_5=10)])
            install(root/'catalog',snapshot);activate(root/'catalog',snapshot['catalogRevision'])
            for content in ['{broken','{}','[]']:
                (merged.parent/'song_data_raw.json').write_text(content)
                self.assertEqual(load_cn_available_chart_keys(merged),{(21,4)})
            _load.cache_clear()
