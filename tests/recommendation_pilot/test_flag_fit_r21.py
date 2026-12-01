from dataclasses import replace
import unittest

from taiko_bot.portfolio.contracts import ChartContext, EvidenceBundle, ModuleResult, PlayerSnapshot
from taiko_bot.portfolio.contracts import RecommendationAction, RecommendationLifecycle, plain
from taiko_bot.portfolio import flag_fit


def fixture(loads, *, stars=7, missing_structure=False):
    charts, candidates, ratings, structures = [], [], {}, {}
    axes = {k:dict(capacity=10, coverage=22) for k in flag_fit.AXES}
    for i, load in enumerate([.6]*6 + loads):
        cid = f'song:{i+1}:course:4'
        complete = i < 6
        score = 960_000
        chart = ChartContext(cid, str(i+1), cid, 4, stars, score, dict(best_score_rank=7 if complete else 6),
                             {'row':{'scoreCeiling':1_000_000}})
        charts.append(chart)
        ratings[cid] = dict(demand={k:10*load for k in axes}, overallDemand=10*load,
                            actual={'accuracy_power':9}, totalNotes=100)
        if not missing_structure:
            stimulus = dict(chart_id=cid, status='available', source_hash=cid, metrics={'noteCount':100},
                            dimensions={k:{'coverage':.24} for k in flag_fit.LOCAL_AXES})
            structures[cid] = dict(id=cid, sourceHash=cid, notes=100, stimulus=stimulus)
        if not complete:
            candidates.append(RecommendationAction('flag',cid,'flag_ziya','银雅','紫雅','private',
                EvidenceBundle('高','private',{'rollSpeedIPS':20}, {'actionability':{'readiness':'ready_now'}}),
                RecommendationLifecycle('best_score_rank',7), target=980_000))
    snap = PlayerSnapshot('pub','fingerprint','catalog','today',charts,{})
    ctx = flag_fit.prepare(snap, axes=axes, ratings=ratings, rating_v2=10, structures=structures)
    return replace(snap,context={'flag_fit':ctx}), ModuleResult('flag',candidates)


class FlagFitTest(unittest.TestCase):
    def test_scoped_reorder_without_threshold_changes(self):
        snap,result = fixture([.65]*10 + [.94]*10 + [1.035]*10 + [1.13])
        adjusted = flag_fit.calibrate(snap, result)
        buckets = [a.evidence.details['flagChallengeFit']['band'] for a in adjusted.candidates[:10]]
        self.assertEqual((7,2,1), (buckets.count('Growth'), buckets.count('Stretch'), buckets.count('Comfort')))
        self.assertEqual(1, adjusted.diagnostics['challengeFit']['Overreach'])
        old = {a.chart_id:a for a in result.candidates}
        for action in adjusted.candidates:
            self.assertEqual(old[action.chart_id], replace(action,evidence=old[action.chart_id].evidence))
            self.assertEqual(old[action.chart_id].evidence.b4, action.evidence.b4)
            self.assertNotIn('flagChallengeFit', old[action.chart_id].evidence.details)

    def test_missing_evidence_and_unresolved_structure(self):
        snap,result = fixture([.94,1.15],missing_structure=True)
        chosen, = flag_fit.calibrate(snap,result).candidates
        self.assertIsNone(chosen.evidence.details['flagChallengeFit']['band'])
        self.assertEqual(result, flag_fit.calibrate(replace(snap,context={}), result))
        with self.assertRaises(ValueError):
            flag_fit.calibrate(replace(snap,fingerprint='updated'), result)

    def test_native_axes_and_history_are_required(self):
        snap,result = fixture([.94], stars=1)
        action, = flag_fit.calibrate(snap,result).candidates
        fit = action.evidence.details['flagChallengeFit']
        self.assertEqual(('Growth', 6, 20_000), (fit['band'], fit['completedCount'], fit['scoreGap']))
        context = plain(snap.context)
        context['flag_fit']['completed']['4:7'] = [6]
        limited, = flag_fit.calibrate(replace(snap,context=context),result).candidates
        self.assertIsNone(limited.evidence.details['flagChallengeFit']['band'])
