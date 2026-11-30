from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from taiko_bot.portfolio import crown
from taiko_bot.portfolio.contracts import ChartContext, CohortEvidence, PlayerSnapshot
from taiko_bot.recommendation_pilot.actionability import SCOPE_FIELDS, target_hash

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


def chart(song, counters, evidence=None):
    record = dict(zip(crown.FIELDS.values(), counters))
    record.update(song_no=song, high_score=1000000)
    return ChartContext(f'song:{song}:course:4', str(song), '样本', 4, 8, 1000000, record,
                        evidence or {}, CohortEvidence(local_score={'q75': 1000000}))


def snapshot(charts, rows=None):
    material = dict(publication='pub', fingerprint='score', catalog_revision='catalog', rows=rows or {})
    return PlayerSnapshot('pub', 'score', 'catalog', NOW.isoformat(), tuple(charts), {'crown': material})


def core(kind):
    return dict(kind=kind, index=70, gap='不可 1', primary=1, secondary=2)


def gauge_evidence(cid):
    action = dict(canonicalChartId=cid, scoreRevision='score', catalogRevision='catalog', profile='user',
                  region='CN', sourceHash='source', portfolioRevision='portfolio', intent='crown_completion',
                  subtype='clear', horizon='near_term', target={'kind':'crown','crown':'clear'})
    action['targetHash'] = target_hash(action)
    scope = {k:action[k] for k in SCOPE_FIELDS}
    attempts = []
    for i in range(3):
        stamp = (NOW - timedelta(days=i)).isoformat()
        attempts.append(dict(attemptId=str(i), occurredAt=stamp, knownAt=stamp, scope=scope, mode='normal',
                             platform='CN', gauge=79, gaugeMin=0, gaugeMax=100, clearRequirement=80,
                             requirementRef='rules:clear', otherClearConditionsKnown=True,
                             otherClearConditionsPassed=True))
    return dict(action=action, evidence=dict(scope=scope, identityVerified=True, availability='active',
                targetSupported=True, evidenceRefs=['attempts'], knownAt=NOW.isoformat(),
                recordSemantics='verified_attempt', crown=dict(platform='CN', mode='normal'),
                attemptWindow={'complete': True,'to':NOW.isoformat(),'from':(NOW-timedelta(days=30)).isoformat()},
                attempts=attempts))


class CrownTests(unittest.TestCase):
    def test_status_semantics_and_completed_goals(self):
        for counters, expected in [((0,0,0),'clear'), ((3,0,0),'full_combo'),
                                   ((0,1,0),'dondaful_combo'), ((0,0,1),None),
                                   ((1,0,None),None), ((1,-1,0),None), (('1','0','0'),'full_combo')]:
            with self.subTest(counters=counters):
                self.assertEqual(crown.next_crown(chart(1,counters).record), expected)
        self.assertTrue(crown.is_completed('full_combo', chart(1,(0,0,1)).record))
        self.assertTrue(crown.is_completed('clear', chart(1,(0,1,0)).record))
        self.assertFalse(crown.is_completed('full_combo', chart(1,(2,0,0)).record))
        self.assertIsNone(crown.next_crown({}))

    def test_core_only_for_exact_next_goal_and_bound_material(self):
        charts = [chart(1,(2,0,0)), chart(2,(1,2,0)), chart(3,(0,0,0)), chart(4,(0,0,1)),
                  chart(5,(2,0,0))]
        rows = {c.chart_id:core(kind) for c,kind in zip(charts,['full_combo','dondaful_combo',
                                                                 'full_combo','full_combo','dondaful_combo'])}
        current = snapshot(charts,rows)
        result = crown.generate(current)
        self.assertEqual([a.kind for a in result.candidates], ['full_combo','dondaful_combo'])
        self.assertTrue(all(not a.evidence.b4 and a.target is None for a in result.candidates))
        self.assertFalse(crown.generate(replace(current, publication='later')).candidates)
        self.assertFalse(crown.generate(snapshot(charts)).candidates)

    def test_clear_requires_recent_gauge_evidence(self):
        record = chart(1,(0,0,0))
        attempts = gauge_evidence(record.chart_id)
        current = snapshot([replace(record,evidence={'crown_attempts':attempts})])
        result = crown.generate(current)
        goal, = result.candidates
        self.assertEqual((goal.kind, goal.evidence.b4['actionability']['readiness']), ('clear','ready_now'))
        self.assertFalse(crown.generate(replace(current,fingerprint='changed')).candidates)
        attempts['evidence']['attempts'][0].pop('clearRequirement')
        self.assertFalse(crown.generate(snapshot([replace(record,evidence={'crown_attempts':attempts})])).candidates)

    def test_aggregate_cannot_claim_recent_attempts(self):
        record = chart(1,(0,0,0))
        attempts = gauge_evidence(record.chart_id)
        attempts['evidence']['recordSemantics'] = 'publication'
        self.assertFalse(crown.generate(snapshot([replace(record,evidence={'crown_attempts':attempts})])).candidates)
