import unittest
from scripts.recommendation_pilot.render_r172 import render_documents


class RenderLocalTests(unittest.TestCase):
    def test_agent_fallback_positions_follow_displayed_agent_not_local(self):
        chart = 'song:1:course:4'
        row = dict(song_id=1, level=4, score=200, target_score=300)
        report = dict(coverage=dict(reader=dict(counts={}), index=dict(accountCount=5,
            validRatingAccountCount=5, observedChartCount=1, accountChartCount=5,
            perAccountChartCoverage={}), localChartDistributions=1, localConditionedDistributions=1,
            localRankingEligible=0, historicalMissing=0, recoveredMissing=0,
            actualParticipatingCharts={m:1 for m in ('M1','M2','M3')},
            actualLocalParticipatingCharts={m:0 for m in ('M1','M2','M3')}),
            latestIntelligence=dict(rating=10, scoreIndex={chart:dict(pb=200,crown={})}),
            focusCharts=[], historicalMissingCharts=[], titles={'1':'Synthetic render fixture'},
            authority={'1:4':dict(officialStar=7)},
            source=dict(sameOwnerInputAsR171=True,sameCatalogAsR171=True), limitations=[],
            selectedEvidence={chart:dict(distribution=dict(q25=100,q50=110,q75=120),
                sourceSelection=dict(selectedSource='agent-export'))},
            targetPositions={chart:dict(goku=dict(conditioned=dict(currentPosition=dict(band='below_q25'),
                targetPosition=dict(band='below_q25'))))}, runs={})
        run = dict(models={m:[row] for m in ('M0','M1','M2','M3')},
                   audit={m:dict(priority=[]) for m in ('M0','M1','M2','M3')})
        report['runs']['goku'] = dict(agentOnly=run, localPreferred=run)
        text = render_documents(report)['real-song-recommendations.md']
        self.assertIn('agent-export；100 / 110 / 120 | 高于Q75 / 高于Q75',text)
        self.assertNotIn('低于Q25',text)
