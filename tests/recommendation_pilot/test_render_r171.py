from copy import deepcopy
import unittest

from scripts.recommendation_pilot import render_r17 as prior_renderer
from scripts.recommendation_pilot.render_r171 import render_documents
from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from test_actionability_r11 import score_fixture
from test_render_r17 import report as old_report


def report():
    data = old_report()
    for run in data['runs'].values():
        run['rawModels'] = deepcopy(run['models'])
        run['beforeModels'] = deepcopy(run['models'])
    data['focusCharts'] = ['song:1:course:4', 'song:2:course:4', 'song:3:course:4',
                           'song:4:course:4', 'song:5:course:4']
    return data


class RenderR171Tests(unittest.TestCase):
    def test_all_modes_models_and_input_immutability(self):
        data = report(); original_labels = deepcopy(prior_renderer.PERSONAL_LABELS)
        for index in range(10):
            mode = f'synthetic-mode-{index}'
            data['runs'][mode] = deepcopy(data['runs']['six:rating'])
            data['rowDetails'][mode] = deepcopy(data['rowDetails']['six:rating'])
        before = deepcopy(data)
        docs = render_documents(data)
        self.assertEqual(set(docs), {'real-song-recommendations.md','focus-chart-comparison.md','owner-acceptance.md'})
        for mode in data['runs']:
            for model in ('M0','M1','M2','M3'):
                self.assertIn(f'## {mode} · {model}', docs['real-song-recommendations.md'])
        self.assertIn('原评价历史项；不重审', docs['real-song-recommendations.md'])
        self.assertEqual(data,before)
        self.assertEqual(prior_renderer.PERSONAL_LABELS,original_labels)

    def test_original_and_daily_positions_are_separate_experimental_labels(self):
        data = report(); chart = 'song:2:course:4'
        context = dict(personalAssessment='too_low', calibration=dict(suggestedTargetScore=960000,
            direction='higher',practiceGap=60000))
        ref = dict(status='available',distribution=dict(q25=880000,q50=910000,q75=940000,
                                                      distinctPlayerCount=50,effectiveSampleSize=40))
        for model, rows in data['runs']['six:rating']['models'].items():
            rows[1].update(target_score=920000,targetContextR16=deepcopy(context),cohortR16=deepcopy(ref))
        data['rowDetails']['six:rating'][chart].update(star=9,crown=dict(full_combo=True))
        docs = render_documents(data); text = docs['real-song-recommendations.md']
        self.assertIn('原目标：Q25–Q75；日常建议：高于Q75',text)
        self.assertIn('原目标 +20,000；日常 +60,000',text)
        self.assertIn('原目标 +20,000；日常 +60,000',docs['focus-chart-comparison.md'])
        self.assertIn('实验策略标记：原目标增量相对 Core 稳定分估计偏小',text)
        self.assertNotIn('个人证据：原目标过低',text)
        self.assertIn('鬼 / ★9',text)
        self.assertIn('https://viewer.sakura-bot.cn/songs/2?difficulty=4',text)
        self.assertIn('FC',text)
        m0 = text.split('## six:rating · M0')[1].split('## six:rating · M1')[0]
        self.assertNotIn('日常建议：高于Q75',m0)

    def test_final_availability_filter_does_not_republish_raw_m0_unavailable_row(self):
        data = report(); run = data['runs']['six:rating']
        for model in run['models']:
            run['models'][model] = [r for r in run['models'][model] if r['song_id'] != 2]
        data['rowDetails']['six:rating']['song:2:course:4'].update(availability='inactive',star=0)
        before = deepcopy(data)
        docs = render_documents(data)
        self.assertNotIn('Synthetic chart 2', docs['real-song-recommendations.md'])
        self.assertIn('原 M0 输出 12 首；当前交付 11 首',docs['real-song-recommendations.md'])
        self.assertIn('未最终展示；不计入 A',docs['focus-chart-comparison.md'])
        self.assertIn('目录未提供',docs['focus-chart-comparison.md'])
        self.assertNotIn('★0',docs['focus-chart-comparison.md'])
        self.assertEqual(data,before)

    def test_changed_slates_list_actual_songs_ids_and_before_after_ranks(self):
        data = report(); run = data['runs']['six:rating']
        run['models']['M1'].pop(1)
        run['models']['M1'].append(dict(song_id=13,level=4,title='Synthetic new chart',score=800000,target_score=850000))
        data['rowDetails']['six:rating']['song:13:course:4'] = dict(availability='active')
        text = render_documents(data)['focus-chart-comparison.md']
        self.assertIn('### six:rating · M1：实际清单变化',text)
        self.assertNotIn('### six:rating · M0：实际清单变化',text)
        self.assertIn('| 移出 | [Synthetic chart 2]',text)
        self.assertIn('song:2:course:4 | 2 | 未展示',text)
        self.assertIn('| 新增 | [Synthetic new chart]',text)
        self.assertIn('song:13:course:4 | 未展示 | 12',text)
        self.assertIn('song:3:course:4 | 3 | 2',text)

    def test_a_uses_actual_calibrated_action_and_stretch_only_stays_empty(self):
        data = report(); chart = 'song:2:course:4'
        action,evidence,now = score_fixture()
        action.update(canonicalChartId=chart,target_score=960000)
        action['targetHash'] = target_hash(action)
        evidence['scope']['canonicalChartId'] = chart
        evidence['prediction']['canonicalChartId'] = chart
        selected = deepcopy(data['runs']['six:rating']['models']['M2'][1])
        selected.update(target_score=960000,action=action,actionability=evaluate(action,evidence,as_of=now),
                        familyId='synthetic-2',actionRole='separate_daily_calibration')
        data['runs']['six:rating']['audit']['M2'] = dict(priority=[selected])
        text = render_documents(data)['real-song-recommendations.md']
        self.assertIn('A 1 首：Ready-Now 1 / Stretch 0；比例 100%',text)
        self.assertIn('日常动作 960000',text)
        self.assertIn('evaluator=b4-contract:score_target',text)
        selected['action']['target_score'] = 970000
        selected['action']['targetHash'] = target_hash(selected['action'])
        selected['actionability'] = evaluate(selected['action'],evidence,as_of=now)
        text = render_documents(data)['real-song-recommendations.md']
        self.assertNotIn('A 1 首',text)
        self.assertIn('比例 null（合法空组）',text)

    def test_five_focus_are_report_scope_and_owner_is_single_overall_review(self):
        data = report(); docs = render_documents(data)
        focus = docs['focus-chart-comparison.md']; owner = docs['owner-acceptance.md']
        for chart in data['focusCharts']:
            self.assertIn(chart,focus)
            self.assertNotIn(chart,owner)
        self.assertNotIn('old-case',owner)
        self.assertIn('本轮一次整体验收',owner)
        self.assertIn('| M0 | | | | | |',owner)
        self.assertIn('保留项原目标数值变化',focus)
        self.assertIn('原25条评价不重发',owner)
        for value in ('Code Validation Passed','Real Recommendation Review Pending',
                      'Owner Accepted / Owner Rejected：尚未决定','停止继续研究，等待 Owner 决定'):
            self.assertIn(value,owner)

    def test_ranking_explanation_limits_claims_about_cohort_and_diversity(self):
        data = report()
        data['runs']['six:rating']['models']['M3'][1]['qualityR16'] = dict(
            reasons=[],signals=dict(sixDimensionFit=dict(band='matched')))
        text = render_documents(data)['real-song-recommendations.md']
        self.assertIn('六维匹配 matched',text)
        self.assertIn('同一质量层内的难度/course、星级、能力方向多样性可能影响次序',text)
        self.assertIn('Cohort 未证明该曲更适合',text)

    def test_focus_structure_stays_compact_and_unknown_predictions_not_invented(self):
        data = report(); details = data['rowDetails']['six:rating']['song:2:course:4']
        details['technicalStructure'] = dict(binding=dict(sourceHash='source',chartRevision='revision'),
            features=dict(tempo_timeline=dict(status='available',value=dict(bars=[dict(hiddenToken=i) for i in range(100)]))))
        text = render_documents(data)['focus-chart-comparison.md']
        self.assertIn('100 条逐小节记录见完整 JSON',text)
        self.assertNotIn('hiddenToken',text)
        self.assertIn('个人预测 unknown',text)

    def test_no_fabricated_focus_when_chart_absent(self):
        data = report(); data['focusCharts'] = ['song:999:course:4']
        text = render_documents(data)['focus-chart-comparison.md']
        self.assertIn('当前输入无候选或证据，未补造目标',text)
        self.assertNotIn('Synthetic chart 999',text)

    def test_m2_does_not_claim_diversity_or_cohort_reranking(self):
        data = report()
        for rows in data['runs']['six:rating']['models'].values():
            rows[1]['qualityR16'] = dict(signals={'sixDimensionFit':{'band':'matched'}})
        text = render_documents(data)['real-song-recommendations.md']
        m2 = text.split('## six:rating · M2')[1].split('## six:rating · M3')[0]
        self.assertIn('M2仅评估目标，保留原候选顺序',m2)
        self.assertNotIn('多样性可能影响次序',m2)
