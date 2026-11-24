"""Authority behavior, failure isolation and lifecycle; no runtime data access."""
import asyncio,copy,hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from taiko_bot.catalog.builder import build
from taiko_bot.catalog.coverage import assess
from taiko_bot.catalog.reader import capture,catalog_scope,_load,CatalogUnavailable,with_catalog
from taiko_bot.catalog.storage import install,activate,rollback,mark_failed
from taiko_bot.catalog.wahlap import validate_pages,IncompleteAuthority,canonical_bytes,ENDPOINT

def song(sid, ura=0):
    return dict(id=sid,song_name_jp=f'Song {sid}',song_name=f'Song {sid}',
        level_1=1,level_2=2,level_3=3,level_4=9,level_5=ura)

def pages(rows):
    result=[]
    for number,part in enumerate([rows,[]],1):
        body=canonical_bytes({'status':0,'data':{'total':len(rows),'list':part}})
        result.append({'query':{'page':number,'pageSize':500,'sort':1},'payload':json.loads(body),
            'httpStatus':201,'sha256':hashlib.sha256(body).hexdigest(),'bytes':len(body),'fetchedAt':'2026-11-24T00:00:00+00:00'})
    return result

def fixture(rows=None, metadata=None, **kwargs):
    return build(validate_pages(pages(rows or [song(1)])),metadata or [song(1)],**kwargs)

class SyntheticEvent:pass

class AuthorityTests(unittest.TestCase):
    def tearDown(self):_load.cache_clear()

    def test_complete_pagination_counts_category_rows_not_unique_ids(self):
        rows=[song(1),{**song(1),'type':'second category'},song(2)]
        source=validate_pages(pages(rows))
        self.assertEqual(source['manifest']['totalRows'],3)
        self.assertEqual(source['manifest']['uniqueSongs'],2)
        self.assertEqual(len(source['duplicateCategories']),1)
        broken=pages(rows);broken[0]['payload']['data']['list'][1]['level_5']=10
        with self.assertRaisesRegex(IncompleteAuthority,'CONFLICT'):validate_pages(broken)

    def test_incomplete_page_total_or_api_error_never_qualifies_absence(self):
        original=pages([song(1)])
        for name,change in [('terminal',lambda p:p.pop()),
            ('total',lambda p:p[-1]['payload']['data'].update(total=2)),
            ('business',lambda p:p[0]['payload'].update(status=1)),
            ('http',lambda p:p[0].update(httpStatus=429)),
            ('difficulty',lambda p:p[0]['payload']['data']['list'][0].update(level_5=True))]:
            with self.subTest(name=name):
                value=copy.deepcopy(original);change(value)
                with self.assertRaises(IncompleteAuthority):validate_pages(value)

    def test_official_release_ignores_enriched_levels_and_raw_failure(self):
        snapshot=fixture(metadata=[dict(song(1,10),shelf_status=1,isPlayed=True),dict(song(2),shelf_status=0)],
            model_keys={'ordinary':{(1,4),(1,5),(2,4)}},coverage={'1:4':'broken TJA record'})
        charts=snapshot['charts']
        self.assertTrue(charts['1:4']['policies']['cn_current_playable']['eligible'])
        self.assertFalse(charts['1:5']['policies']['cn_current_playable']['eligible'])
        self.assertFalse(charts['2:4']['policies']['cn_current_playable']['eligible'])
        self.assertTrue(charts['1:4']['policies']['recommendation_eligible']['ordinary']['eligible'])
        self.assertEqual(charts['1:4']['parserStatus'],'INVALID')
        self.assertTrue(charts['2:4']['policies']['historical_score']['eligible'])
        self.assertTrue(charts['2:4']['policies']['catalog_display']['eligible'])
        self.assertNotIn('isPlayed',snapshot['songs'][0])

    def test_model_absence_degrades_recommendation_only(self):
        snapshot=fixture(model_keys={'ordinary':set(),'target':set()})
        chart=snapshot['charts']['1:4']
        self.assertTrue(chart['policies']['cn_current_playable']['eligible'])
        self.assertFalse(chart['policies']['recommendation_eligible']['ordinary']['eligible'])
        self.assertTrue(snapshot['songs'][0]['catalog']['catalogDisplay'])
        self.assertFalse(snapshot['charts']['1:5']['exists'])
        self.assertFalse(snapshot['charts']['1:5']['policies']['catalog_display']['eligible'])

    def test_changed_or_missing_tja_isolates_features_and_preserves_other_songs(self):
        from taiko_bot.catalog.resources import validate_coverage
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'TAIKO_ESE_ROOT':directory}):
            root=Path(directory);raw=b'TITLE:one\n';(root/'one.tja').write_bytes(raw)
            metadata=[dict(song(1),tja_path='one.tja'),dict(song(2),tja_path='missing.tja')]
            original={'1:4':{'sourceHash':hashlib.sha256(raw).hexdigest(),'rawAvailability':'AVAILABLE','parserStatus':'COMPLETE','features':{'basicNoteSequence':'AVAILABLE'}}}
            before=validate_coverage(metadata,original,root)
            self.assertEqual(before['1:4']['features']['basicNoteSequence'],'AVAILABLE')
            self.assertEqual(before['2:4']['rawAvailability'],'MISSING')
            (root/'one.tja').write_bytes(b'corrupt changed chart')
            after=validate_coverage(metadata,original,root)
            snapshot=fixture(rows=[song(1),song(2)],metadata=metadata,coverage=after,model_keys={'ordinary':{(1,4),(2,4)}})
            for key in ['1:4','2:4']:
                self.assertFalse(snapshot['charts'][key]['policies']['chart_analysis_eligible']['basicNoteSequence']['eligible'])
                self.assertTrue(snapshot['charts'][key]['policies']['cn_current_playable']['eligible'])

    def test_permanent_chart_identity_survives_display_id_migration(self):
        first=fixture()
        second=fixture(rows=[song(9)],metadata=[dict(song(9),legacy_ids=[1])],previous=first)
        self.assertEqual(first['charts']['1:4']['chartId'],second['charts']['9:4']['chartId'])
        self.assertEqual(second['aliases']['1'],9)

    def test_immutable_atomic_activation_rollback_and_scope(self):
        a=fixture();b=fixture(rows=[song(2)],metadata=[song(1),song(2)])
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'TAIKO_CATALOG_ROOT':directory}):
            root=Path(directory);ma=install(root,a);mb=install(root,b);activate(root,a['catalogRevision'])
            before=(root/'revisions'/a['catalogRevision']/'catalog.json').read_bytes()
            with catalog_scope() as pinned:
                activate(root,b['catalogRevision'])
                self.assertEqual(capture().revision,pinned.revision)
                self.assertEqual(capture().song_ids(),{1})
            self.assertEqual(capture().song_ids(),{2})
            pointer=(root/'active.json').read_bytes();mark_failed(root,'API_TIMEOUT')
            self.assertEqual(pointer,(root/'active.json').read_bytes())
            self.assertEqual(capture().health['state'],'stale')
            rollback(root,a['catalogRevision']);self.assertEqual(capture().song_ids(),{1})
            self.assertEqual(before,(root/'revisions'/a['catalogRevision']/'catalog.json').read_bytes())
            self.assertEqual((root/'revisions'/a['catalogRevision']/'catalog.json').stat().st_nlink,1)
            self.assertNotEqual((root/'active.json').stat().st_ino,(root/'revisions'/a['catalogRevision']/'catalog.json').stat().st_ino)

    def test_hash_mismatch_cannot_be_activated(self):
        snapshot=fixture()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);install(root,snapshot)
            file=root/'revisions'/snapshot['catalogRevision']/'catalog.json'
            file.chmod(0o600);file.write_bytes(b'{}')
            with self.assertRaises(CatalogUnavailable):activate(root,snapshot['catalogRevision'])
            self.assertFalse((root/'active.json').exists())

    def test_async_handler_scope_is_lazy_and_retains_nonebot_typed_signature(self):
        from nonebot.dependencies.utils import get_typed_signature
        @with_catalog
        async def handler(event:'SyntheticEvent'):
            await asyncio.sleep(0)
            return event
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'TAIKO_CATALOG_ROOT':directory}):
            event=SyntheticEvent()
            self.assertIs(asyncio.run(handler(event)),event)
            self.assertIs(get_typed_signature(handler).parameters['event'].annotation,SyntheticEvent)

    def test_feature_oracles_keep_relative_time_and_unverified_capabilities_separate(self):
        record={'status':'PARTIAL','sourceHash':'fixture','diagnostics':[],
            'rawCommands':[{'command':'LEVELHOLD'}], 'hasScroll':True,
            'courses':{'oni':{'paths':{'normal':{'noteCount':3,'diagnostics':[],
                'eventTimeline':[{'kind':'NOTE','type':t,'timeMs':v} for t,v in [('1',0),('3',500),('2',1000)]]}}}}}
        coverage=assess(record,'oni');path=coverage['staticPaths']['normal']
        self.assertEqual(path['peakNotesInHalfOpen1000ms'],2)
        self.assertEqual(path['relativeIntervalHistogramMs'],{500:2})
        self.assertEqual(path['bigNotes'],1)
        self.assertEqual(coverage['features']['basicNoteSequence'],'AVAILABLE')
        for feature in ['offset','scroll','branch']:self.assertEqual(coverage['features'][feature],'NEEDS_VALIDATION')
        self.assertEqual(coverage['features']['patternFeatures'],'UNAVAILABLE')
        record['courses']['oni']['paths']['normal']['eventTimeline'][0]['timeMs']=float('nan')
        self.assertEqual(assess(record,'oni')['features']['basicNoteSequence'],'UNAVAILABLE')

if __name__=='__main__':unittest.main()


class ConsumerPortTests(unittest.TestCase):
    def test_current_ports_ignore_conflicting_or_missing_legacy_files(self):
        from taiko_bot.public_catalog_cache import revision,load_public_json
        from taiko_bot.runtime.player.client.b30_support.song_visibility import load_song_index as b30_index
        from taiko_bot.runtime.player.client.display_support.song_visibility import load_song_index as display_index
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as directory:
            root=Path(directory);snapshot=fixture()
            install(root/'catalog',snapshot);activate(root/'catalog',snapshot['catalogRevision'])
            with patch.dict(os.environ,{'TAIKO_CATALOG_ROOT':str(root/'catalog')}):
                path=root/'songs/song_data.json'
                self.assertEqual(revision(path)[1],snapshot['catalogRevision'])
                self.assertEqual(len(load_public_json(path)),1)
                self.assertEqual(set(b30_index()),{1});self.assertEqual(set(display_index()),{1})
                from taiko_bot.services.public_api import load_alias_data
                self.assertEqual(load_alias_data(),snapshot["searchAliases"])
                path.parent.mkdir();path.write_text('[{"id":99,"shelf_status":0}]')
                self.assertEqual(set(b30_index()),{1});self.assertEqual(set(display_index()),{1})


class PositionProjectionTests(unittest.TestCase):
    def test_reference_cannot_authorize_membership_and_missing_reference_degrades_order(self):
        from taiko_bot.catalog.positions import project_positions
        from taiko_bot.song_positions import GENRES
        rows=[{**song(1),'type':'南梦宫原创音乐'}]
        authority=validate_pages(pages(rows))
        reference={'version':1,'updated_at':'2026-11-20T00:00:00+08:00','categories':{name:{'ordered':[],'pending':[]} for name in GENRES.values()}}
        reference['categories']['南梦宫原创音乐']['ordered']=[99,1]
        result=project_positions(authority,reference)
        self.assertEqual(result['index']['categories']['南梦宫原创音乐'],{'ordered':[1],'pending':[]})
        for bad in [None,{},'{broken']:
            result=project_positions(authority,bad)
            self.assertEqual(result['index']['categories']['南梦宫原创音乐'],{'ordered':[],'pending':[1]})


class HistoricalIdentityTests(unittest.TestCase):
    def test_deleted_metadata_and_dropped_aliases_retain_historical_identity(self):
        first=fixture(metadata=[{**song(1),'legacy_ids':[41],'ourtaiko_ids':['persistent-one']},song(9)])
        second=fixture(metadata=[song(1)],previous=first)
        self.assertEqual(second['aliases']['41'],1)
        self.assertIn(9,{row['id'] for row in second['songs']})
        self.assertTrue(second['charts']['9:4']['policies']['historical_score']['eligible'])
        self.assertFalse(second['charts']['9:4']['policies']['cn_current_playable']['eligible'])
        self.assertTrue(any(row['namespace']=='ourtaiko' and row['key']=='persistent-one' for row in second['sourceAliases']))

    def test_previous_activation_is_verified_instead_of_reset_on_corruption(self):
        from taiko_bot.catalog.storage import previous_snapshot
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as directory:
            root=Path(directory);self.assertIsNone(previous_snapshot(root))
            first=fixture();install(root,first);activate(root,first['catalogRevision'])
            self.assertEqual(previous_snapshot(root)['catalogRevision'],first['catalogRevision'])
            pointer=json.loads((root/'active.json').read_bytes());pointer['sha256']='0'*64
            (root/'active.json').write_text(json.dumps(pointer))
            with self.assertRaises(CatalogUnavailable):previous_snapshot(root)


class FeatureSchemaTests(unittest.TestCase):
    def test_unverified_feature_schema_cannot_authorize_analysis(self):
        good={'rawAvailability':'AVAILABLE','parserStatus':'COMPLETE','parserVersion':'fixture-v1','sourceHash':'a'*64,'features':{'basicNoteSequence':'AVAILABLE'},'diagnostics':[]}
        self.assertTrue(fixture(coverage={'1:4':good})['charts']['1:4']['policies']['chart_analysis_eligible']['basicNoteSequence']['eligible'])
        for changes in [{'parserStatus':'UNVERIFIED'},{'parserVersion':None},{'sourceHash':'unverified'},{'diagnostics':'malformed'}]:
            chart=fixture(coverage={'1:4':{**good,**changes}})['charts']['1:4']
            self.assertFalse(chart['policies']['chart_analysis_eligible']['basicNoteSequence']['eligible'])
            self.assertTrue(chart['policies']['cn_current_playable']['eligible'])
