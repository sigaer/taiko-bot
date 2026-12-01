from dataclasses import replace
from datetime import timedelta
import unittest

from taiko_bot.portfolio.contracts import ChartContext, CohortEvidence, PlayerSnapshot, plain
from taiko_bot.portfolio.pb import generate
from taiko_bot.recommendation_pilot.actionability_r18 import target_action
from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary
from test_actionability_r11 import score_fixture


def chart(song=1, stable=948000, challenge=966000, confidence='High'):
    _, evidence, stamp = score_fixture()
    chart_id = f'song:{song}:course:4'
    evidence['scope']['canonicalChartId'] = evidence['prediction']['canonicalChartId'] = chart_id
    reference = dict(source='local-userdata', grade='stronger_reference', playerCount=60,
                     effectiveSampleSize=48, q25=890000, q50=950000, q75=970000)
    v1 = dict(status='available', scoreCeiling=1100000, evidence=evidence,
              stableScoreEstimate=960000, predictedPB=990000)
    row = dict(canonicalChartId=chart_id, familyId=f'song:{song}', song_id=song, title='合成曲',
               level=4, star=7, currentPB=900000, scoreCeiling=1100000, cohort=reference, viewerUrl='')
    quality = dict(status='strong', interval=[925000, 992000], medianAbsoluteNormalizedError=0.015)
    def slot(target, kind):
        action = target_action(dict(row, prediction=v1), target, kind, stamp)
        return dict(executableTarget=target, action=action, sourceModel='V1', targetPosition='q25_to_q50')
    decision = dict(confidence=confidence, targets=dict(stable=slot(stable, 'stable'),
        pb_challenge=slot(challenge, 'pb_challenge')), quality=dict(V1=quality, V2=quality),
        agreement=dict(state='Agreement'), personalRhythm=dict(status='Normal Performance'),
        cohort=cohort_summary(reference, 900000, stable, challenge))
    return ChartContext(chart_id, row['familyId'], row['title'], 4, 7, 900000, {'high_score':900000},
        dict(row=row, decision=decision, prediction=dict(V1=v1, V2=dict(predictedPB=988000))),
        CohortEvidence(local_score=reference))


def snapshot(*charts):
    return PlayerSnapshot('pub', 'score', 'catalog', score_fixture()[2].isoformat(), charts, {})


class PortfolioPBTests(unittest.TestCase):
    def test_all_played_pool_preserves_two_scores_and_independent_evidence(self):
        result = generate(snapshot(*(chart(song) for song in range(1, 13))))
        self.assertEqual(len(result.candidates), 12)
        action = result.candidates[0]
        self.assertEqual((action.target, action.challenge), (948000, 966000))
        self.assertEqual(action.lifecycle.threshold, action.target)
        self.assertEqual(action.evidence.details['models']['V2']['stable'], None)
        self.assertEqual(action.evidence.details['cohort']['positions']['challenge'], 'q50_to_q75')
        self.assertEqual(action.evidence.details['cohort']['ESS'], 48)
        self.assertEqual(action.evidence.b4['actionability']['readiness'], 'ready_now')

    def test_missing_stable_and_suspended_decisions_never_fill_quota(self):
        winter = chart(2, stable=None, challenge=966200)
        result = generate(snapshot(winter, chart(3, confidence='Low'), chart(4, confidence='Insufficient')))
        self.assertFalse(result.candidates)
        self.assertEqual(dict(result.diagnostics['challenge_only']), {winter.chart_id:966200})
        self.assertIsNone(generate(snapshot(chart(challenge=None))).candidates[0].challenge)

    def test_stale_mismatched_or_already_met_evidence_cannot_be_reused(self):
        original = chart()
        self.assertFalse(generate(snapshot(replace(original, current_pb=955000))).candidates)
        data = plain(original.evidence)
        data['prediction']['V1']['evidence']['estimate']['currentBestScore'] = 1000
        self.assertFalse(generate(snapshot(replace(original, evidence=data))).candidates)
        later = score_fixture()[2] + timedelta(days=31)
        self.assertFalse(generate(replace(snapshot(original), as_of=later.isoformat())).candidates)

    def test_tampered_action_hash_and_identity_withheld(self):
        original = chart()
        data = plain(original.evidence)
        data['decision']['targets']['stable']['action']['action']['target_score'] = 940000
        data['row']['canonicalChartId'] = 'wrong'
        self.assertFalse(generate(snapshot(replace(original, evidence=data))).candidates)
        data['row']['canonicalChartId'] = original.chart_id
        self.assertFalse(generate(snapshot(replace(original, evidence=data))).candidates)


def check_owner_replay(snapshot, result, baseline):
    """Private one-shot replay check over the reviewed R1.9.1 Publication.

    Use only when the frozen baseline and the replay have the same player scores.
    A challenge-only row remains verifiable even though it cannot fill a stable slot.
    """
    actions = {a.chart_id: a for a in result.candidates}
    preserved = []
    for chart in snapshot.charts:
        chart_id = chart.chart_id
        if chart_id not in baseline['decisions']:
            continue
        decision = baseline['decisions'][chart_id]
        before = decision['targets']
        observed = actions.get(chart_id)
        if observed and (observed.target, observed.challenge) != tuple(
                before[k]['executableTarget'] for k in ('stable', 'pb_challenge')):
            raise ValueError('PB actions differ from supported R1.9.1 targets')
        if decision['confidence'] in ('Low', 'Insufficient') and observed:
            raise ValueError('Suspended score action was restored')
        if chart.course == 5 and chart.title in ('NEKOKUJIRA', '彁', 'Central Dogma Pt.1'):
            if observed or chart_id in result.diagnostics['challenge_only']:
                raise ValueError('A reviewed numerical suspension was lost')
            if chart.title == 'Central Dogma Pt.1' and decision['confidence'] != 'Insufficient':
                raise ValueError('Insufficient personal evidence must remain visible')
            preserved.append(chart_id)
        if chart.course == 4 and chart.title.startswith('冬龙'):
            if result.diagnostics['challenge_only'].get(chart_id) != 966200:
                raise ValueError('The accepted winter challenge changed')
            preserved.append(chart_id)
    if len(preserved) != 4:
        raise ValueError('Expected the four named historical charts in the same-input replay')
    adjusted = {r['canonicalChartId'] for r in baseline['changes']
                if r['kind'] == 'pb_challenge' and any(change['reason'] ==
                    'simple_structure_empirical_challenge_quantile' for change in r['acceptance'])}
    chart_index = {c.chart_id: c for c in snapshot.charts}
    for chart_id in adjusted:
        if chart_id not in chart_index:
            continue
        expected = baseline['decisions'][chart_id]['targets']['pb_challenge']['executableTarget']
        source = chart_index[chart_id]
        slot = source.evidence['decision']['targets']['pb_challenge']
        actual = slot.get('executableTarget')
        if actual != expected or (chart_id in actions and actions[chart_id].challenge != expected):
            raise ValueError('The simple-chart challenge adjustment changed')
    return dict(namedRegressions=len(preserved), simpleAdjustments=len(adjusted & chart_index.keys()),
                rankedStableActionsChecked=len(actions))
