import copy
import unittest

from taiko_bot.portfolio.viewer_facts import freeze_parser_observation, project_facts


class FrozenFacts(unittest.TestCase):
    def setUp(self):
        self.raw = dict(models={'V1':dict(stable=93,pb=99,support='strong')}, cohortSource='local-userdata',
                        cohort=dict(playerCount=5, ESS=3, quality='limited', q25=90, q50=96, q75=98))
        self.action = dict(module='pb', currentScore=95,target=97,challenge=100,evidence=dict(details=self.raw))
        self.record = dict(high_score=95)

    def facts(self):
        return project_facts(self.action,self.record)

    def test_signed_score_residual_and_independent_estimates(self):
        facts = self.facts()
        self.assertEqual([facts[k]['value'] for k in ('stableEstimate','pbEstimate','personalResidual','challengeGap')],
                         [93,99,-4,5])
        self.raw['models']['V1']['pb'] = 88
        self.assertEqual(self.facts()['personalResidual']['value'],7)
        self.raw['models']['V1']['support'] = 'poor'
        self.assertEqual(self.facts()['personalResidual']['status'],'low_confidence')
        self.record.clear()
        self.assertIsNone(self.facts()['personalResidual']['value'])
        self.raw['models'].clear()
        self.assertIsNone(self.facts()['stableEstimate']['value'])
        self.assertIsNone(self.facts()['pbEstimate']['value'])

    def test_b4_proof_must_match_action_chart_and_target(self):
        self.action.update(chart_id='song:1:course:4')
        for scope in (dict(canonicalChartId='song:2:course:4'), dict(target_score=98)):
            self.action['evidence']['b4'] = dict(action=scope)
            with self.assertRaises(ValueError):
                self.facts()

    def test_cohort_gate_and_closed_payload(self):
        cohort = self.raw['cohort']
        cohort['accounts'] = ['private']
        self.assertEqual(set(self.facts()['cohort']['value']),{'players','ess','q25','q50','q75'})
        for change,status in [({'playerCount':4},'insufficient_sample'),({'ESS':2.99},'insufficient_sample'),
                              ({'ESS':6},'low_confidence'),({'q25':97},'low_confidence'),({'ESS':None},'missing')]:
            before = copy.deepcopy(cohort)
            cohort.update(change)
            self.assertEqual(self.facts()['cohort'],dict(source='rating_weighted_pb',status=status,value=None))
            cohort.update(before)
        self.raw['cohortSource'] = 'unknown'
        self.assertIsNone(self.facts()['cohort']['value'])

    def test_parser_capture_checks_chart_and_source_and_drops_events(self):
        source = 'c'*64
        action = dict(module='specialist',chart_id='song:2:course:4',evidence=dict(details=dict(sourceHash=source)))
        entry = dict(id=action['chart_id'],sourceHash=source,timing=dict(notes=88,sourceHash=source,
                     timingChanges=[{'type':'DELAY'},{'type':'BPMCHANGE'}],events=['private']))
        freeze_parser_observation(action,entry)
        facts = project_facts(action,{})
        self.assertEqual(facts['noteCount']['value'],88)
        self.assertEqual(facts['tempoChanges']['value'],1)
        self.assertNotIn('private',str(action))
        action['chart_id'] = 'song:3:course:4'
        with self.assertRaises(ValueError):
            project_facts(action,{})
        del action['evidence']['details']['parserObservation']
        freeze_parser_observation(action,entry)
        self.assertIsNone(project_facts(action,{})['noteCount']['value'])

    def test_compact_fields_from_actual_tja_parser(self):
        from hashlib import sha256
        from taiko_bot.portfolio.catalog_structure import measure
        chart = dict(id='song:2:course:4',course=4,stars=9,notes=64)
        raw = ('TITLE:Test\nBPM:120\nCOURSE:Oni\nLEVEL:9\n#START\n' + '11221122,\n'*4
               + '#BPMCHANGE 150\n' + '11221122,\n'*4 + '#END\n').encode()
        source = sha256(raw).hexdigest()
        entry = dict(measure(chart,raw,source),id=chart['id'],sourceHash=source)
        action = dict(module='specialist',chart_id=chart['id'],evidence=dict(details=dict(sourceHash=source)))
        freeze_parser_observation(action,entry)
        facts = project_facts(action,{})
        self.assertEqual(facts['noteCount']['value'],64)
        self.assertEqual(facts['tempoChanges']['value'],1)
        self.assertNotIn('timingChanges',str(facts))

    def test_crown_higher_disjoint_counters_and_absence(self):
        action = dict(module='crown',kind='dondaful_combo',evidence=dict(details=dict(core=dict(kind='dondaful_combo'))))
        record = dict(clear_cnt=0,full_combo_cnt=1,dondaful_combo_cnt=0)
        facts = project_facts(action,record)
        self.assertEqual(facts['attained']['value'],'full_combo')
        self.assertEqual(facts['nextCrown']['value'],'dondaful_combo')
        self.assertEqual(facts['condition']['value'],'all_good')
        self.assertIsNone(project_facts(action,{})['attained']['value'])
        with self.assertRaises(ValueError):
            project_facts(action,dict(record,dondaful_combo_cnt=1))
