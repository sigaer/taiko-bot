from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from taiko_bot.portfolio.contracts import ChartContext
from taiko_bot.portfolio.phase2_contract import ChartStimulus, DimensionStimulus, RoundOneAction
from taiko_bot.portfolio.specialist_p2_fit import evaluate, select
from taiko_bot.portfolio.specialist_p2_profile import _v2_profile, center_gaps, diagnose


def chart(song=1):
    return ChartContext(f'song:{song}:course:4',str(song),'合成谱面',4,8,900000,
        dict(song_no=song,level=4,high_score=900000,good_cnt=90,ok_cnt=9,ng_cnt=1,dondaful_combo_cnt=0),
        dict(row={'scoreCeiling':1000000},feature={'combo':100},rhythm={'sourceHash':'bound'}))


def observation():
    demands={'speed':.95,'stamina':.86,'rhythm':.87,'accuracy_power':.9,'complex':.89,'big_song':.90}
    return dict(ratios=demands, demand={d:r*10 for d,r in demands.items()},
                actual={d:r*9 for d,r in demands.items()},accuracy=.945,totalNotes=100)


def structure(speed=True, coverage=.4, others=.18):
    dims={k:DimensionStimulus(k!='speed' or speed,40,coverage if k=='speed' else others,'持续证据')
          for k in ('speed','stamina','rhythm','complex')}
    return ChartStimulus(chart().chart_id,'bound','available',dims)


class DiagnosisTests(unittest.TestCase):
    def test_normalization_and_disagreement(self):
        def axes(high,low):
            return {k:dict(headroom=v,capacity=2 if k=='speed' else 8,top20=['one'],coverage=30,
                           recentImprovedTop20=0) for k,v in (('speed',high),('stamina',low),('rhythm',.10))}
        keys={k:k for k in axes(.15,.06)}
        a=center_gaps(axes(.15,.06),{},keys)
        b=center_gaps(axes(.08,.14),{},keys)
        self.assertFalse(diagnose(a,b)['speed']['confirmed'])
        self.assertIn('分歧',diagnose(a,b)['speed']['explanation'])
        self.assertTrue(diagnose(a,a)['speed']['confirmed'])
        self.assertIsNone(diagnose(a,a)['big_song']['v2'])

    def test_genuine_v2_candidate_pool(self):
        cols='id,title,difficulty,totalNotes,sub_constant_1,main_constant,sub_constant_2,stamina,handspeed,burst,complex,rhythm\n'
        charts=[chart(i) for i in range(1,29)]
        records=[dict(c.record) for c in charts[:24]]
        # 25 retains a Publication row dropped by the V2 scorer, 26..28 are unplayed.
        records.append(dict(charts[24].record,good_cnt=0,ok_cnt=0,ng_cnt=0))
        charts[24]=replace(charts[24],record=records[-1])
        charts[25:]=[replace(c,record={},current_pb=None) for c in charts[25:]]
        with tempfile.TemporaryDirectory() as path:
            csv=Path(path)/'rating.csv'
            csv.write_text(cols+''.join(f'{i},S{i},oni,100,10,11,12,10,11,13,9,10\n' for i in range(1,29)))
            axes,rows,pool,meta=_v2_profile({'songs':records},csv,charts,{},set())
        self.assertEqual(len(meta['official']),6)
        self.assertIn('burst',axes)
        self.assertIn(charts[-1].chart_id,pool['speed'])
        self.assertNotIn(charts[24].chart_id,pool['speed'])
        self.assertFalse(rows[charts[-1].chart_id]['actual'])
        self.assertGreater(rows[charts[0].chart_id]['actual']['speed'],0)


class FitTests(unittest.TestCase):
    def evaluate(self,d,obs=None,source=None,previous=(),enabled=True):
        obs=obs or observation()
        return evaluate(chart(),d,obs,obs,source or structure(),{'v1','v2'},previous,use_structure=enabled)

    def test_temporal_gate_and_ablation(self):
        self.assertTrue(self.evaluate('speed')['eligible'])
        self.assertFalse(self.evaluate('speed',source=structure(False,.07))['eligible'])
        self.assertTrue(self.evaluate('speed',source=structure(False,.07),enabled=False)['eligible'])
        self.assertFalse(self.evaluate('speed',source=replace(structure(),source_hash='different'))['eligible'])
        self.assertFalse(self.evaluate('speed',source=structure(True,.3,.66))['eligible'])

    def test_precision_cannot_be_proved_by_note_count(self):
        self.assertTrue(self.evaluate('accuracy_power')['eligible'])
        self.assertFalse(self.evaluate('accuracy_power',source=structure(True,.5,.5))['eligible'])
        obs=observation()
        obs['totalNotes']=10000
        self.assertFalse(self.evaluate('accuracy_power',obs)['eligible'])
        obs=observation()
        obs['ratios'].update(speed=1.03,complex=1.01,stamina=1.02)
        self.assertFalse(self.evaluate('accuracy_power',obs)['eligible'])

    def test_missing_rating_observation_cannot_create_headroom(self):
        first=observation()
        first['actual']['speed']=first['demand']['speed']
        second=dict(observation(),actual={})
        gate=evaluate(chart(),'speed',first,second,structure(),{'v1'},(),use_structure=True)
        self.assertFalse(gate['eligible'])
        self.assertIn('当前单谱表现已达到两版参照练习水平',gate['reasons'])

    def test_owner_decisions_preserve_scope(self):
        review=[RoundOneAction('specialist','train_speed','REJECT',{})]
        self.assertFalse(self.evaluate('speed',previous=review)['eligible'])
        self.assertTrue(self.evaluate('stamina',previous=review)['eligible'])

    def test_unique_weak_and_progression(self):
        def item(stage,prior=None):
            return dict(eligible=True,progression=stage,previousStatus=prior,bottlenecks={},sources=['v1'],
                        loadRatio=.96)
        diag={'speed':dict(confirmed=True,relativeDeficit=.09),'complex':dict(confirmed=False,relativeDeficit=0)}
        rows={str(i):{'speed' if i<4 else 'complex':item('巩固' if i==4 else '进阶')} for i in range(8)}
        families={cid:'same' if cid in ('0','1') else cid for cid in rows}
        rows['5']['complex']['previousStatus']='ACCEPT'
        selected=select(rows,diag,families)
        self.assertEqual(len(selected),6)
        self.assertEqual(sum(d=='speed' for _,d,_ in selected),3)
        self.assertEqual(len({families[c] for c,_,_ in selected}),6)
        self.assertTrue(any(c=='5' for c,_,_ in selected))
        self.assertTrue(any(r['progression']=='巩固' for _,_,r in selected))
