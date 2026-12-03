from copy import deepcopy
import unittest
from scripts.recommendation_pilot.catalog_scope_r171 import scope_catalog


def fixture():
    rows = [dict(id=i, shelf_status=0, level_4=9, resource_revision='old') for i in (1,2)]
    authority = dict(catalogRevision='official-capture', sourceManifest=[dict(source='official',fetchedAt='recorded')],
        songs=[dict(r,metadataShelfStatus=0,catalog=dict(metadataLevels={'4':9})) for r in rows],
        charts={f'{i}:4':dict(chartId=f'song:{i}:course:4', policies={'cn_current_playable':{'eligible':True}}) for i in (1,2)})
    bundle = dict(candidateContexts={'six:stamina':{str(i):dict(technicalFeatures=dict(status='available',
        binding={'canonicalChartId':f'song:{i}:course:4'},features={'sample':'value'})) for i in (1,2)}})
    return authority, rows, bundle


class CatalogScopeTests(unittest.TestCase):
    def test_resource_only_refresh_preserves_logical_chart_and_other_structure(self):
        authority, rows, bundle = fixture(); rows[0]['resource_revision']='new'
        original=deepcopy((authority,rows,bundle))
        scoped, features, audit=scope_catalog(authority,rows,bundle)
        self.assertTrue(audit['membershipAndDifficultyMetadataUnchanged'])
        self.assertEqual(audit['resourceMetadataChangedSongs'],[1])
        self.assertEqual(scoped['charts'],authority['charts'])
        self.assertEqual(features['candidateContexts']['six:stamina']['1']['technicalFeatures']['status'],'unknown')
        self.assertEqual(features['candidateContexts']['six:stamina']['2'],bundle['candidateContexts']['six:stamina']['2'])
        self.assertEqual((authority,rows,bundle),original)

    def test_difficulty_change_is_local_and_not_guessed_as_official_release(self):
        authority, rows, bundle=fixture(); rows[0]['level_4']=0
        scoped,_,audit=scope_catalog(authority,rows,bundle)
        self.assertFalse(scoped['charts']['1:4']['policies']['cn_current_playable']['eligible'])
        self.assertTrue(scoped['charts']['2:4']['policies']['cn_current_playable']['eligible'])
        self.assertEqual(audit['affectedAvailabilityCharts'],['song:1:course:4'])

    def test_metadata_levels_not_official_override_are_compared(self):
        authority,rows,bundle=fixture()
        authority['songs'][0]['level_4']=10
        scoped,features,audit=scope_catalog(authority,rows,bundle)
        self.assertTrue(audit['membershipAndDifficultyMetadataUnchanged'])
        self.assertEqual(features,bundle)
