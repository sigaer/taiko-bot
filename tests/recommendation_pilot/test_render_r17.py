"""Synthetic private-review rendering; no real player data is embedded."""
from copy import deepcopy
import unittest

from scripts.recommendation_pilot.render_r17 import render_documents, select_detailed_cases
from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from test_actionability_r11 import score_fixture


def row(song, **extra):
    return dict(song_id=song, level=4, title=f'Synthetic chart {song}', score=900000,
                target_score=990000, **extra)


def report():
    rows = [row(i) for i in range(1, 13)]
    run = dict(models={name: deepcopy(rows) for name in ('M0', 'M1', 'M2', 'M3')},
               evaluatedModels={name: deepcopy(rows) for name in ('M1', 'M2', 'M3')}, audit={})
    return dict(runs={'six:rating': run}, rowDetails={'six:rating': {
                    f'song:{i}:course:4': {'availability':'active'} for i in range(1, 13)}},
                latestIntelligence={'rating': 10, 'sixDimensions': {'stamina': 9}},
                status={'codeValidation': 'Pending', 'ownerReviewPending': True},
                historicalCases=[{'canonicalChartId': 'song:1:course:4', 'caseId': 'old-case'}])


class RenderR17Tests(unittest.TestCase):
    def test_all_models_and_modes_render_actual_rows_with_unknown_evidence(self):
        data = report()
        prototype = data['runs']['six:rating']
        for i in range(10):
            data['runs'][f'synthetic-mode-{i}'] = deepcopy(prototype)
        before = deepcopy(data)
        docs = render_documents(data)
        text = docs['real-song-recommendations.md']
        for mode in data['runs']:
            for model in ('M0', 'M1', 'M2', 'M3'):
                self.assertIn(f'## {mode} · {model}', text)
        for value in ('https://viewer.sakura-bot.cn/songs/1?difficulty=4', 'song:1:course:4',
                      'skillStimulus:unknown', '未分组', '比例 null', '原评价历史项；不重审'):
            self.assertIn(value, text)
        self.assertEqual(data, before)

    def test_detailed_review_excludes_history_and_is_deterministic(self):
        data = report()
        cases = select_detailed_cases(data)
        self.assertEqual(len(cases), 10)
        self.assertEqual(cases, select_detailed_cases(data))
        self.assertNotIn('song:1:course:4', {case['chart'] for case in cases})
        self.assertEqual(len({case['chart'] for case in cases}), 10)
        docs = render_documents(data)
        self.assertNotIn('old-case', docs['owner-acceptance.md'])
        self.assertNotIn('song:1:course:4', docs['detailed-score-analysis.md'])
        self.assertIn('| M0 | | | | |', docs['owner-acceptance.md'])
        self.assertIn('|  |  |  |  |  |  |', docs['owner-acceptance.md'])

    def test_explicit_cases_are_real_current_rows_and_missing_cases_not_invented(self):
        data = report()
        data['detailedCases'] = [dict(mode='six:rating', chart='song:1:course:4'),
                                 dict(mode='six:rating', chart='song:2:course:4'),
                                 dict(mode='six:rating', chart='song:999:course:4')]
        docs = render_documents(data)
        self.assertIn('本批可用新案例 1 条', docs['detailed-score-analysis.md'])
        self.assertNotIn('song:999:course:4', docs['owner-acceptance.md'])

    def test_per_model_classification_and_pb_metadata_do_not_change_raw_rows(self):
        data = report()
        chart = 'song:2:course:4'
        details = dict(availability='active', star=9, currentPB=905000, crown={'full_combo':True},
            classificationByModel={
                'M1': {'group':'D', 'reason':'active chart exploration; level unknown',
                       'contractRef':'docs/batch4/priority-actionability-contract.md', 'readiness':'not_actionable'},
                'M2': {'group':'B', 'reason':'specific improvement; capacity exclusion',
                       'contractRef':'docs/batch4/priority-actionability-contract.md', 'readiness':'ready_now'}})
        data['rowDetails']['six:rating'][chart] = details
        data['runs']['six:rating']['models']['M0'][1]['score'] = None
        before = deepcopy(data)
        text = render_documents(data)['real-song-recommendations.md']
        self.assertIn('905000', text)
        self.assertIn('D / not_actionable', text)
        self.assertIn('B / ready_now', text)
        self.assertIn('鬼 / ★9', text)
        self.assertEqual(data, before)

    def test_inactive_difficulty_remains_visible_but_never_gets_a_group_or_zero_star(self):
        data = report()
        chart = 'song:2:course:4'
        action, evidence, now = score_fixture()
        action.update(canonicalChartId=chart, target_score=960000)
        action['targetHash'] = target_hash(action)
        evidence['scope']['canonicalChartId'] = chart
        evidence['prediction']['canonicalChartId'] = chart
        ready = dict(row(2), action=action, actionability=evaluate(action, evidence, as_of=now),
                     familyId='synthetic-2')
        data['runs']['six:rating']['audit']['M2'] = {'priority':[ready]}
        data['rowDetails']['six:rating'][chart] = dict(star=0, availability='inactive',
            availabilityEvidence={'reason':'OFFICIAL_DIFFICULTY_NOT_OFFERED', 'officialStar':0,
                                  'policy':'synthetic-authority-policy'},
            classificationByModel={model: {'group':'D', 'reason':'stale classification', 'contractRef':'B4'}
                                   for model in ('M0', 'M1', 'M2', 'M3')})
        data['detailedCases'] = [dict(mode='six:rating', chart=chart)]
        before = deepcopy(data)
        docs = render_documents(data)
        text = docs['real-song-recommendations.md']
        self.assertIn('Synthetic chart 2', text)
        self.assertIn('鬼 / 目录未提供', text)
        self.assertNotIn('★0', text)
        self.assertIn('当前国行难度未提供，不建议按该动作尝试', text)
        self.assertIn('未分组 / not_actionable', text)
        self.assertNotIn('A / ready_now', text)
        self.assertNotIn('D /', text)
        self.assertIn('synthetic-authority-policy', docs['detailed-score-analysis.md'])
        self.assertEqual(data, before)

    def test_actual_priority_action_and_empty_a_for_stretch_only(self):
        data = report()
        action, evidence, now = score_fixture()
        action.update(canonicalChartId='song:2:course:4', target_score=960000)
        action['targetHash'] = target_hash(action)
        evidence['scope']['canonicalChartId'] = action['canonicalChartId']
        evidence['prediction']['canonicalChartId'] = action['canonicalChartId']
        ready = dict(row(2), action=action, actionability=evaluate(action, evidence, as_of=now),
                     familyId='synthetic-2', actionRole='separate_daily_calibration', originalTargetScore=990000)
        ready['target_score'] = 960000
        self.assertEqual(ready['actionability']['readiness'], 'ready_now')
        data['runs']['six:rating']['audit']['M2'] = {'priority':[ready]}
        text = render_documents(data)['real-song-recommendations.md']
        self.assertIn('A / ready_now; 日常动作 960000', text)
        self.assertIn('A 1 首 / Ready-Now 1 首；比例 100%', text)
        stretch = deepcopy(ready)
        stretch['action']['target_score'] = 970000
        stretch['action']['targetHash'] = target_hash(stretch['action'])
        stretch['actionability'] = evaluate(stretch['action'], evidence, as_of=now)
        data['runs']['six:rating']['audit']['M2']['priority'] = [stretch]
        self.assertNotIn('A / reasonable_stretch', render_documents(data)['real-song-recommendations.md'])

    def test_m1_hides_calibration_and_group_only_context_is_not_personal_label(self):
        data = report()
        candidate = data['runs']['six:rating']['models']['M1'][1]
        candidate['targetContextR16'] = dict(personalAssessment='unknown',
            currentPosition={'band':'below_q25'}, targetPosition={'band':'above_q75'},
            calibration={'suggestedTargetScore':950000, 'direction':'lower', 'practiceGap':50000})
        data['runs']['six:rating']['models']['M2'][1] = deepcopy(candidate)
        docs = render_documents(data)
        text = docs['real-song-recommendations.md']
        m1 = text.split('## six:rating · M1')[1].split('## six:rating · M2')[0]
        m2 = text.split('## six:rating · M2')[1].split('## six:rating · M3')[0]
        self.assertNotIn('950000 (lower', m1)
        self.assertIn('950000 (lower', m2)
        self.assertIn('个人证据：未知', m1)
        self.assertNotIn('个人证据：原目标过高', m1)

    def test_m0_side_context_and_bound_structure_are_read_only_and_explicit(self):
        data = report()
        chart = 'song:2:course:4'
        context = dict(personalAssessment='unknown', currentPosition={'band':'below_q25'},
            targetPosition={'band':'above_q75'}, signedGap=90000,
            calibration={'suggestedTargetScore':950000, 'direction':'lower', 'practiceGap':50000})
        binding = dict(canonicalChartId=chart, chartRevision='synthetic-revision', sourceHash='synthetic-hash')
        data['rowDetails']['six:rating'][chart] = dict(
            cohort=dict(status='available', distribution=dict(q25=910000, q50=930000, q75=950000,
                         distinctPlayerCount=30, effectiveSampleSize=22)),
            modelContextByModel={'M0':context, 'M1':context, 'M2':context},
            technicalStructure=dict(binding=binding, extractorVersion='synthetic-r13', features={
                'local_density':dict(**binding, extractorVersion='synthetic-r13', status='available',
                    value={'peakOneSecondWindow':{'startSeconds':12.5, 'notesPerSecond':14},
                           'meanNotesPerSecond':6.2, 'bars':[{'bar':1}]},
                    coverage='supported-timing', limitations=['notation-only-not-hand-technique']),
                'branch_semantics':dict(status='unknown', value=None, coverage='none',
                                       limitations=['branch_semantics_not_supported'])}))
        data['detailedCases'] = [dict(mode='six:rating', chart=chart)]
        before = deepcopy(data)
        docs = render_documents(data)
        text = docs['real-song-recommendations.md']
        m0 = text.split('## six:rating · M0')[1].split('## six:rating · M1')[0]
        self.assertIn('旁列证据，不参与 M0', m0)
        self.assertIn('910000/930000/950000', m0)
        self.assertIn('目标：高于Q75', m0)
        self.assertNotIn('950000 (lower', m0)
        analysis = docs['detailed-score-analysis.md']
        for expected in ('局部密度（击打数/秒）', '12.5', '14', '6.2', 'synthetic-revision',
                         'synthetic-hash', 'synthetic-r13', 'supported-timing',
                         'notation-only-not-hand-technique', 'branch_semantics_not_supported'):
            self.assertIn(expected, analysis)
        m1 = next(line for line in analysis.splitlines() if line.startswith('| M1 |'))
        self.assertNotIn('950000 (lower', m1)
        self.assertEqual(data, before)

    def test_reason_and_position_labels_are_readable_without_difficulty_inference(self):
        data = report()
        candidate = data['runs']['six:rating']['models']['M1'][1]
        candidate['qualityR16'] = {'reasons': ['LARGE_PERSONAL_GAP_WITH_GROUP_CONTEXT',
                                              'CROSSES_SOURCE_IQR_NOT_PERSONAL_IMPOSSIBILITY']}
        candidate['targetContextR16'] = dict(currentPosition={'band':'below_q25'},
            targetPosition={'band':'above_q75'}, personalAssessment='unknown', signedGap=90000)
        before = deepcopy(data)
        text = render_documents(data)['real-song-recommendations.md']
        self.assertIn('PB：低于Q25；目标：高于Q75；个人证据：未知；分差：90000', text)
        self.assertIn('PB 与目标分差较大', text)
        self.assertIn('不据此判定个人不可达', text)
        self.assertNotIn('LARGE_PERSONAL_GAP_WITH_GROUP_CONTEXT', text)
        self.assertNotIn('个人证据：原目标过高', text)
        self.assertEqual(data, before)

    def test_m0_original_full_pool_goal_and_personal_prediction_fields(self):
        data = report()
        run = data['runs']['six:rating']
        run['models']['M0'] = [row(1)]
        run['evaluatedModels']['M0'] = [row(1), dict(row(2), target_score=985000)]
        data['detailedCases'] = [dict(mode='six:rating', chart='song:2:course:4')]
        data['rowDetails']['six:rating']['song:2:course:4'] = dict(personalPrediction=dict(
            evidence=dict(estimate=dict(currentBestScore=900000, stableScore=960000, pbScore=990000,
                                       reliability=.8, scoreUpperBound=1200000),
                          prediction=dict(stableNeighborCount=5, pbNeighborCount=4, poolKind='same_difficulty',
                                          poolCount=18, dataSufficiency='ok', targetIdentityExcluded=True,
                                          featureCutoff='2026-11-29T01:00:00+08:00',
                                          modelVersion='synthetic-predictor'),
                          evidenceRefs=['synthetic-personal-source']),
            limitations=['synthetic-validation-only']))
        before = deepcopy(data)
        docs = render_documents(data)
        analysis = docs['detailed-score-analysis.md']
        m0 = next(line for line in analysis.splitlines() if line.startswith('| M0（'))
        self.assertIn('未入 Top20；全池原生成器2', m0)
        self.assertIn('985000', m0)
        for expected in ('独立个人预测依据', '| stableNeighborCount | 5 |', '| pbNeighborCount | 4 |',
                         '| targetIdentityExcluded | True |', '| reliability | 0.8 |',
                         '2026-11-29T01:00:00+08:00', '960000', 'synthetic-validation-only'):
            self.assertIn(expected, analysis)
        m0_slate = docs['real-song-recommendations.md'].split('## six:rating · M0')[1].split('## six:rating · M1')[0]
        self.assertNotIn('Synthetic chart 2', m0_slate)
        self.assertEqual(data, before)
