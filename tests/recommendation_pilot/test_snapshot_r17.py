from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from scripts.recommendation_pilot.snapshot_r17 import capture_lineage,diff_scores
from scripts.recommendation_pilot.player_intelligence_r17 import render_score_updates
from taiko_store.publication import PublicationStore


def payload(score=900000,**extra):
    return dict(songs=[dict(song_no=1,level=4,high_score=score,play_cnt=3,
                           clear_cnt=1,full_combo_cnt=0,dondaful_combo_cnt=0)],**extra)


def publish(store,value):
    with store.exclusive():
        store.commit({'current':json.dumps(value,sort_keys=True).encode()})
        view=store.reader()
        return dict(playerId=store.identity,publication=view.publication,
            scoreSha256=sha256(view.current_raw()).hexdigest(),fileTimes=view.file_times('current'))


def tree_state(root):
    return {str(p.relative_to(root)):(p.read_bytes(),p.stat().st_mtime_ns,p.stat().st_ctime_ns)
            for p in root.rglob('*') if p.is_file()}


class SnapshotTests(unittest.TestCase):
    def test_renderer_separates_first_observed_completion_from_known_crossing(self):
        old=payload();new=payload(950000)
        new['songs'].append(dict(song_no=2,level=5,high_score=800000))
        update=diff_scores(old,new,goals=[dict(song_id=1,level=4,target_score=930000,target_key='goku'),
            dict(song_id=2,level=5,target_score=700000,target_key='jinya')])
        intelligence=dict(rating=10,sixDimensions={'体力':10},ratingSamples=20,
            scoreIndex={'song:1:course:4':{'title':'Synthetic Known Crossing'},
                        'song:2:course:5':{'title':'Synthetic Enriched First Observation'}})
        snapshots=[dict(meta=self.anchor,intelligence=intelligence)]
        before=deepcopy((snapshots,update))
        text=render_score_updates(dict(status='anchored'),snapshots,[update])
        crossing,first=text.split('首次观测已满足原目标（不能证明跨越时间）：',1)
        self.assertIn('Synthetic Known Crossing',crossing.split('新满足的原目标：',1)[1])
        self.assertNotIn('Synthetic Enriched First Observation',crossing.split('新满足的原目标：',1)[1])
        self.assertIn('Synthetic Enriched First Observation',first)
        self.assertIn('原快照未观测到可比较成绩',first)
        self.assertEqual((snapshots,update),before)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.store=PublicationStore(self.root/'userdata','synthetic-r17')
        self.anchor=publish(self.store,payload())

    def tearDown(self):
        self.temp.cleanup()

    def test_chronological_lineage_counts_scores_not_commits_and_is_read_only(self):
        publish(self.store,payload())
        publish(self.store,payload(profile={'synthetic':True}))
        latest=publish(self.store,payload(950000))
        before=tree_state(self.root)
        result=capture_lineage(self.store,self.anchor)
        chain=result['chain']
        self.assertEqual(chain['status'],'anchored')
        self.assertEqual(chain['commitCount'],4)
        self.assertEqual(chain['newCommitCount'],3)
        self.assertEqual(chain['scoreUpdateCount'],1)
        self.assertEqual(chain['rawSnapshotChangeCount'],2)
        self.assertEqual(chain['sameContentCommitCount'],1)
        self.assertEqual(chain['scoreUnchangedCommitCount'],2)
        self.assertEqual(chain['distinctScoreSnapshotCount'],2)
        self.assertEqual(result['snapshots'][0]['meta']['publication'],self.anchor['publication'])
        self.assertEqual(result['snapshots'][-1]['meta']['publication'],latest['publication'])
        self.assertIn('commitFileTimes',result['snapshots'][0]['meta'])
        self.assertEqual(tree_state(self.root),before)
        self.assertIsNone(self.store._mode)

    def test_same_current_anchor_is_one_snapshot_zero_updates(self):
        result=capture_lineage(self.store,self.anchor)
        self.assertEqual(result['chain']['commitCount'],1)
        self.assertEqual(result['chain']['scoreUpdateCount'],0)

    def test_bounded_lineage_is_explicitly_incomplete(self):
        publish(self.store,payload(950000))
        result=capture_lineage(self.store,self.anchor,max_commits=1)
        self.assertEqual(result['chain']['status'],'incomplete')
        self.assertEqual(result['chain']['reason'],'bounded_commit_limit')
        self.assertIsNone(result['chain']['newCommitCount'])
        self.assertEqual(result['snapshots'][-1]['current']['songs'][0]['high_score'],950000)

    def test_pruned_ancestor_keeps_valid_current_and_marks_gap(self):
        publish(self.store,payload(950000))
        (self.store.commits/(self.anchor['publication']['commitId']+'.json')).unlink()
        result=capture_lineage(self.store,self.anchor)
        self.assertEqual(result['chain']['reason'],'ancestor_commit_not_retained')
        self.assertEqual(len(result['snapshots']),1)

    def test_exact_anchor_scope_hash_and_times_are_required(self):
        for key,value in (('playerId','another-player'),('scoreSha256','0'*64),('fileTimes',{'mtime':0,'ctime':0})):
            with self.subTest(key=key):
                changed=deepcopy(self.anchor);changed[key]=value
                with self.assertRaises(ValueError):
                    capture_lineage(self.store,changed)
        self.assertIsNone(self.store._mode)

    def test_pending_is_not_recovered_and_no_lock_created(self):
        (self.store.base/'pending.json').write_text('{}')
        before=tree_state(self.root)
        with self.assertRaisesRegex(ValueError,'pending'):
            capture_lineage(self.store,self.anchor)
        self.assertEqual(tree_state(self.root),before)
        (self.store.base/'pending.json').unlink()
        (self.store.base/'lock').unlink()
        with self.assertRaises(FileNotFoundError):
            capture_lineage(self.store,self.anchor)
        self.assertFalse((self.store.base/'lock').exists())

    def test_score_and_crown_changes_counter_observations_and_completed_goal(self):
        old=payload();new=payload(950000)
        new['songs'][0].update(full_combo_cnt=1,play_cnt=9)
        new['songs'].append(dict(song_no=2,level=5,high_score=800000))
        before=deepcopy((old,new))
        result=diff_scores(old,new,goals=[dict(song_id=1,level=4,target_score=930000,target_key='goku'),
            dict(song_id=1,level=4,target_key='full_combo'),dict(song_id=2,level=5,target_score=700000)])
        first=result['changes'][0]
        self.assertEqual(first['pbDelta'],50000)
        self.assertTrue(first['crownChanges']['full_combo']['transitionedToComplete'])
        self.assertEqual(first['sourceCounterChanges']['play_cnt']['delta'],6)
        self.assertEqual(result['summary']['newCharts'],1)
        self.assertEqual(result['summary']['completedGoalStatuses']['newly_met_observed'],2)
        self.assertEqual(result['summary']['completedGoalStatuses']['met_at_first_observation'],1)
        self.assertNotIn('sessions',first)
        self.assertEqual((old,new),before)

    def test_missing_removed_and_lower_scores_are_not_filled_or_repaired(self):
        old=payload();new=payload(800000)
        new['songs'][0].pop('play_cnt')
        result=diff_scores(old,new)
        self.assertEqual(result['summary']['pbLowerObservedCharts'],1)
        self.assertIsNone(result['changes'][0]['sourceCounterChanges']['play_cnt']['current'])
        self.assertIsNone(result['changes'][0]['sourceCounterChanges']['play_cnt']['delta'])
        removed=diff_scores(old,{'songs':[]})
        self.assertTrue(removed['changes'][0]['recordRemoved'])
        self.assertIsNone(removed['changes'][0]['currentPB'])

    def test_ambiguous_duplicate_chart_is_locally_unavailable(self):
        old=payload();new=payload(950000)
        new['songs'].append(dict(song_no=1,level=4,high_score=960000))
        result=diff_scores(old,new)
        self.assertEqual(result['changes'],[])
        self.assertEqual(result['identityDiagnostics']['current']['ambiguousCharts'],['song:1:course:4'])

    def test_order_only_update_is_not_score_update(self):
        a=payload();a['songs'].append(dict(song_no=2,level=4,high_score=800000))
        first=publish(self.store,a)
        a['songs'].reverse();publish(self.store,a)
        result=capture_lineage(self.store,first)
        self.assertEqual(result['chain']['scoreUpdateCount'],0)
        self.assertEqual(result['chain']['rawSnapshotChangeCount'],1)
