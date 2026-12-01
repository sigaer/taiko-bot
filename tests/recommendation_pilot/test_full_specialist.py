from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.portfolio.catalog_structure import build,read_index
from taiko_bot.portfolio.contracts import ChartContext
from taiko_bot.portfolio.full_specialist import evaluate_pool, select, SpecialistSelection
from taiko_bot.portfolio.specialist_similar import references
from taiko_bot.portfolio.specialist_v2_fit import PHYSICAL

RAW=b'TITLE:Test\nBPM:120\nOFFSET:0\nCOURSE:Oni\nLEVEL:8\n#START\n'+b'11111111,\n'*24+b'#END\n'
AXIS='accuracy_power'


class IndexedSpecialistTests(unittest.TestCase):
    def entry(self,n=1):
        return dict(id=f'song:{n}:course:4',song=n,course=4,stars=8,notes=192,title=str(n),path=f'{n}.tja')

    def test_partial_catalog_and_content_addressed_reuse(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'1.tja').write_bytes(RAW)
            cache=root/'index.gz'
            charts=[self.entry(),self.entry(2)]
            first=build(charts,root,cache,'r1',{})
            self.assertEqual((first['indexed'],first['offered']),(1,2))
            with patch('taiko_bot.portfolio.catalog_structure.measure',side_effect=AssertionError):
                second=build(charts,root,cache,'r1',{},previous=cache)
            self.assertEqual(second['reused'],1)
            (root/'1.tja').write_bytes(RAW.replace(b'LEVEL:8',b'LEVEL:7'))
            third=build(charts,root,cache,'r2',{},previous=cache)
            self.assertEqual((third['indexed'],third['reused']),(0,0))
            header,rows=read_index(cache)
            self.assertEqual(header['catalogRevision'],'r2')
            self.assertIn('mismatch',rows[charts[0]['id']]['error'])
            self.assertIn('FileNotFound',rows[charts[1]['id']]['error'])

    def test_single_player_section_with_lyrics_and_branches(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp); path=p/'index.gz';cid=self.entry()['id']
            single=RAW.replace(b'#START',b'STYLE:SINGLE\n#START\n#LYRIC example')
            (p/'1.tja').write_bytes(single+b'STYLE:DOUBLE\n#START P1\n1111,\n#END\n')
            build([self.entry()],p,path,'r',{})
            self.assertIn('timing',read_index(path)[1][cid])
            branched=RAW.replace(b'#START\n',b'#START\n#BRANCHSTART p,50,80\n#N\n11221122,\n#E\n11221122,\n#M\n11221122,\n#BRANCHEND\n')
            (p/'1.tja').write_bytes(branched)
            build([dict(self.entry(),notes=200)],p,path,'r',{})
            branch=read_index(path)[1][cid]
            self.assertEqual(branch['error'],'branch_route_unspecified')
            self.assertEqual(set(branch['routes']),{'N','E','M'})

    def test_unplayed_admission_and_exclusions(self):
        from taiko_bot.portfolio.catalog_structure import measure
        from hashlib import sha256
        chart=self.entry()
        h=sha256(RAW).hexdigest()
        measured=measure(chart,RAW,h)
        # Unique test identities and signatures stand for genuinely different charts.
        index={}; charts={}; ratings={}; observed={}
        axes={k:dict(coverage=40,relativeDeficit=.04) for k in (*PHYSICAL,AXIS)}
        for i in range(7):
            cid=f'song:{i+1}:course:4'
            entry=dict(chart,**deepcopy(measured))
            entry['stimulus']['chart_id']=cid
            entry['noteSignature']='sig'+str(i)
            record=dict(good_cnt=180,ok_cnt=12,ng_cnt=0) if i else {}
            charts[cid]=ChartContext(cid,str(i),'test'+str(i),4,8,None,record,{'rhythm':{'sourceHash':h}})
            index[cid]=entry
            levels={k:.84 for k in PHYSICAL};levels[AXIS]=.96
            ratings[cid]=dict(actual={k:8 for k in levels} if i else {},demand={k:9 for k in levels},ratios=levels,totalNotes=192)
            if i:
                observed[cid]=dict(good=180,ok=12,ng=0)
        cid=next(iter(charts)); pools={k:[cid] if k==AXIS else [] for k in axes}
        refs=references(cid,AXIS,charts,index,ratings,observed)
        self.assertTrue(refs['eligible'])
        rows,ranks,_=evaluate_pool(charts,index,ratings,pools,axes,{},set())
        self.assertEqual(ranks[AXIS],[cid])
        action=SpecialistSelection([(cid,AXIS)],rows,charts,[AXIS],{}).generate(None).candidates[0]
        self.assertEqual(action.status,'本谱暂无实绩')
        self.assertIn('相似谱',action.reason)
        self.assertFalse(charts[cid].record)
        # A foreign timing or note total must never exempt a mixed pattern.
        for field,value in [('sourceHash','other'),('notes',999)]:
            timing=index[cid]['timing']
            with patch.dict(timing,{field:value}):
                self.assertFalse(evaluate_pool(charts,index,ratings,pools,axes,{},set())[1][AXIS])
        blocked={cid:[dict(kind='train_accuracy_power',status='REJECT')]}
        self.assertFalse(evaluate_pool(charts,index,ratings,pools,axes,blocked,set())[1][AXIS])
        for peer in list(observed)[:5]:
            index[peer]['noteSignature']=index[cid]['noteSignature']
        self.assertFalse(references(cid,AXIS,charts,index,ratings,observed)['eligible'])
        self.assertFalse(evaluate_pool(charts,index,ratings,pools,axes,{},set())[1][AXIS])

    def test_structural_fit_uses_measured_peers_without_inventing_a_constant(self):
        from taiko_bot.portfolio.specialist_structural_fit import extend_without_constants
        from taiko_bot.portfolio.catalog_structure import measure
        from hashlib import sha256
        # Identical statistics for different test families exercise the missing-constant branch.
        source=RAW.replace(b'11111111',b'1111111111111111')
        base=dict(self.entry(),notes=384)
        entry=dict(base,**measure(base,source,sha256(source).hexdigest()))
        ids=[f'song:{i}:course:4' for i in range(1,5)]
        charts={k:SimpleNamespace(family=k,title=k,stars=8,record={}) for k in ids}
        index={k:dict(entry,noteSignature=k) for k in ids}
        models={k:dict(ratios={'stamina':.94},actual={'stamina':8.9},demand={'stamina':9}) for k in ids[1:]}
        counts={k:dict(good=370,ok=14,ng=0) for k in models}
        rows={k:{'stamina':dict(stage='进阶',load=.94,rank=i,source='direct')} for i,k in enumerate(models,1)}
        ranks={'stamina':list(models)}
        extend_without_constants(charts,index,models,counts,set(),{},rows,ranks)
        self.assertIn(ids[0],ranks['stamina'])
        fit=rows[ids[0]]['stamina']
        self.assertEqual(fit['demandSource'],'similar')
        self.assertNotIn('load',fit)
        self.assertEqual(fit['reference']['supporters'],3)

    def test_axis_selection_does_not_copy_old_six_and_deduplicates(self):
        axes={k:dict(relativeDeficit=.04 if k==AXIS else .02) for k in (*PHYSICAL,AXIS)}
        charts={str(i):SimpleNamespace(family=str(i//2)) for i in range(16)}
        ranks={k:[str(i*2),str(i*2+1)] for i,k in enumerate(axes)}
        selected=select(ranks,[AXIS,'burst','speed'],charts,axes)
        self.assertEqual(len(selected),6)
        self.assertEqual(len({charts[c].family for c,_ in selected}),6)
        self.assertEqual([axis for _,axis in selected[:3]],[AXIS,'burst','speed'])
        self.assertIn(('0','stamina'),selected)
        self.assertNotIn(('1','stamina'),selected)
        # Changing a candidate's own dimension rank changes the chosen chart.
        ranks['stamina'].reverse()
        self.assertIn(('1','stamina'),select(ranks,[AXIS,'burst','speed'],charts,axes))

    def test_precision_coverage_bands_preserve_tiers_and_indirect_candidates(self):
        from taiko_bot.portfolio.precision_fit import rank_key, rank_full_precision

        def candidate(cid, whole, quarter, last_four, *, other_load=.8, stage='巩固'):
            timing = dict(whole={'stable': whole}, patternStability=.90,
                          quarters=[{'stable': min(whole, quarter)}]*4,
                          lastQuarter={'stable': quarter}, lastFourBars={'stable': last_four})
            row = dict(timeline=timing, stage=stage, load=.9, otherLoads={'speed': other_load})
            return rank_key((cid, row), miss_rate=0)

        keys = [
            candidate('indirect-leader', .969, .98, .98),
            candidate('direct-uneven-tail', .9686, 1, .83),
            candidate('direct-steady-tail', .968, .91, .92),
            # Close to the previous entry, outside the band anchored at .969.
            candidate('next-band', .9679, 1, 1),
            # Exact ties between indirect charts still have a reproducible order.
            candidate('indirect-b', .96, .92, .92),
            candidate('indirect-a', .96, .92, .92),
            # Same whole coverage, distinct original fit tiers.
            candidate('challenge', .969, 1, 1, stage='挑战'),
            candidate('secondary', .969, 1, 1, other_load=.95),
        ]
        observed = {'direct-uneven-tail', 'direct-steady-tail', 'next-band', 'challenge', 'secondary'}
        expected = ['direct-steady-tail', 'direct-uneven-tail', 'indirect-leader', 'next-band',
                    'indirect-a', 'indirect-b', 'challenge', 'secondary']
        for order in (keys, reversed(keys)):
            self.assertEqual(rank_full_precision(order, observed), expected)
        self.assertEqual(rank_full_precision([], {}), [])

    def test_complex_tracks_use_verified_results_and_repeated_sections(self):
        from taiko_bot.portfolio.specialist_complex import BREAKTHROUGH, CONSOLIDATION
        from taiko_bot.portfolio.specialist_v2_fit import fit

        ids = ['below', 'equal', 'above', 'bottleneck', 'incomplete', 'unsupported', 'blocked']
        charts, index, models = {}, {}, {}
        ratings = [8, 10, 11, 12, 12, 12, 12]
        section_lengths = [(20, 10), (40, 4), (25, 16), (40, 35), (30, 20), (30, 20), (30, 20)]
        for cid, actual, durations in zip(ids, ratings, section_lengths):
            counts = dict(good_cnt=90, ok_cnt=9, ng_cnt=1 if cid!='incomplete' else 0)
            chart = ChartContext(cid,cid,cid,4,9,None,counts,{'rhythm':{'sourceHash':cid}})
            charts[cid] = chart
            dims = {a:dict(supported=False,coverage=0) for a in ('stamina','speed','rhythm')}
            sections = [dict(startSeconds=start,endSeconds=start+length,startMeasure=bar,endMeasure=bar+2)
                        for start,length,bar in zip((0,60),durations,(1,12))]
            dims['complex'] = dict(supported=cid!='unsupported',coverage=.66,description='混色段',
                                   metrics={'longestSections':sections})
            stim = dict(chart_id=cid,source_hash=cid,status='available',dimensions=dims)
            index[cid] = dict(timing={},stimulus=stim,burst={},notes=100)
            loads = {a:.90 for a in (*PHYSICAL,AXIS)}
            if cid=='bottleneck':
                loads['speed'] = 1.05
            models[cid] = dict(totalNotes=100,actual={a:actual for a in loads},
                               demand={a:10 for a in loads},ratios=loads)
        history = {'blocked':[dict(kind='train_complex',status='REJECT')]}
        def replay(deficit, pool=ids):
            axes = {'complex':dict(coverage=40,relativeDeficit=deficit)}
            return evaluate_pool(charts,index,models,{'complex':pool},axes,history,set())[:2]
        rows, ranks = replay(-.03)
        self.assertEqual(ranks['complex'], ['above','equal','bottleneck','below'])
        self.assertEqual(rows['above']['complex']['trainingMode'], CONSOLIDATION)
        self.assertEqual(rows['above']['complex']['secondLongestSeconds'], 16)
        self.assertEqual(rows['below']['complex']['trainingMode'], BREAKTHROUGH)
        self.assertEqual(rows['below']['complex']['modeRank'], 1)
        self.assertEqual(replay(.03)[1]['complex'], ['below','above','equal','bottleneck'])
        self.assertEqual(replay(-.03,['below'])[1]['complex'], ['below'])
        self.assertEqual(replay(.03,['equal'])[1]['complex'], ['equal'])
        self.assertTrue(all(rows[c]['complex']['reasons'] for c in ids[-3:]))
        self.assertFalse(fit(charts['above'],'complex',models['above'],index['above']['stimulus'],{},[])['eligible'])

    def test_precision_mixed_colours_need_independent_pressure(self):
        from taiko_bot.portfolio.specialist_v2_fit import precision_mix_coverage
        def coverage(broad,repeat,rapid):
            return precision_mix_coverage(broad,{'repeat':repeat,'competing':{'complex':rapid}})['upper']
        self.assertAlmostEqual(coverage(.70,.98,.03),.05)
        self.assertAlmostEqual(coverage(.70,.40,.03),.63)
        self.assertAlmostEqual(coverage(.70,.98,.48),.50)
        self.assertAlmostEqual(coverage(0,.98,.48),.48)
        self.assertAlmostEqual(coverage(.12,.40,.03),.12)

    def test_competing_bottleneck_requires_two_independent_performance_gaps(self):
        from taiko_bot.portfolio.full_specialist import competing_bottlenecks
        model=dict(actual={a:8.5 for a in PHYSICAL},demand={a:10 for a in PHYSICAL},ratios={a:.95 for a in PHYSICAL})
        model['actual']['complex']=4
        self.assertFalse(competing_bottlenecks(model,'complex'))
        model['ratios']['speed']=1.06
        self.assertFalse(competing_bottlenecks(model,'complex'))
        model['actual']['speed']=6
        self.assertEqual(competing_bottlenecks(model,'complex'),['speed'])
        model['actual']['complex']=9
        self.assertFalse(competing_bottlenecks(model,'complex'))
