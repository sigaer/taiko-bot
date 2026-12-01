"""Bounded acceptance invariants for real R1.7.1 outputs; no outcome claims."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from taiko_bot.recommendation_pilot.actionability import target_hash, compose_priority
from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical


def validate_report(report):
    latest, source = report['latestIntelligence'], report['source']
    assert source['player']['scoreSha256'] == latest['scoreRevision']
    assert source['player']['publication'] == latest['publication']
    assert source['currentFingerprint'] == latest['fingerprint']
    assert report['includedPublications'][-1] == latest['publication']
    assert report['lineage']['status'] == 'anchored'
    assert report['status']['ownerReview'] == 'Real Recommendation Review Pending'
    assert report['status']['ownerDecision'] is None
    assert set(report['runs']) == {'goku','jinya','full_combo','dondaful','six:rating',
        'six:stamina','six:speed','six:rhythm','six:complex','six:accuracy_power','six:daigouryoku'}
    personal, total, actions = set(), 0, 0
    for mode, run in report['runs'].items():
        raw = run['rawModels']['M0']
        assert raw == run['beforeModels']['M0']
        if source['sameScoreInputAsR17'] and source['sameCatalogInputAsR17']:
            assert raw == run['historicalR17Models']['M0']
        assert run['models']['M0'] == [r for r in raw if report['rowDetails'][mode][canonical(r)]['availability']=='active']
        originals = {canonical(r):r for r in run['evaluatedModels']['M0']}
        originals.update({canonical(r):r for r in raw})
        for model in ('M0','M1','M2','M3'):
            rows = run['models'][model]
            assert len(rows) <= 20 and len({canonical(r) for r in rows}) == len(rows)
            for row in rows:
                chart = canonical(row); detail = report['rowDetails'][mode][chart]
                assert detail['availability']=='active' and detail['availabilityEvidence']['eligible'] is True
                assert detail['title'] and 'Synthetic' not in detail['title']
                assert type(detail['star']) in (int,float) and 1 <= detail['star'] <= 10
                assert row.get('score') == latest['scoreIndex'].get(chart, {}).get('pb')
                assert row.get('target_score') == originals[chart].get('target_score')
                total += 1
            priority = run['audit'][model]['priority']
            assert compose_priority(priority, limit=20) == priority
            assert {canonical(r) for r in priority} <= {canonical(r) for r in rows}
            assert sum(r['actionability']['readiness']=='ready_now' for r in priority)*2 >= len(priority)
            for row in priority:
                assert row['action']['scoreRevision'] == latest['scoreRevision']
                assert row['action']['targetHash'] == target_hash(row['action'])
                assert row['actionability']['targetHash'] == row['action']['targetHash']
                assert row['target_score'] == row['action']['target_score']
            actions += len(priority)
        for chart, detail in report['rowDetails'][mode].items():
            prediction = detail.get('personalPrediction')
            if prediction:
                assert prediction['action']['scoreRevision'] == latest['scoreRevision']
                assert prediction['action']['profile'] == latest['fingerprint']
                assert prediction['evidence']['prediction']['targetIdentityExcluded'] is True
                personal.add(chart)
    assert len(set(report['focusCharts'])) == 5
    assert all(any(chart in details for details in report['rowDetails'].values()) for chart in report['focusCharts'])
    assert len({c['canonicalChartId'] for c in report['historicalCases']}) == 25
    assert all(report['evidenceDiagnostics'][k] is False for k in
        ('oldPlayerEvidenceReused','oldOwnerVetoesReused','oldPredictionEvidenceReused'))
    return dict(displayedRows=total, priorityActions=actions, latestPersonalCharts=len(personal),
        rawM0Unchanged=True, allDisplayedChartsCurrentCN=True, allModelsSameInput=True,
        originalTargetsUnchanged=True, priorityRatioPassed=True, ownerDecisionPending=True)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('directory', type=Path)
    args = parser.parse_args(); directory = args.directory.resolve()
    assert not directory.is_relative_to(ROOT)
    assert directory.stat().st_mode & 0o777 == 0o700
    for name in ('comparison.json','latest-player-intelligence.json','real-song-recommendations.md',
                 'focus-chart-comparison.md','owner-acceptance.md','limitations.md','aggregate.json'):
        path = directory/name
        assert path.is_file() and path.stat().st_size and path.stat().st_mode & 0o777 == 0o600
    report = json.loads((directory/'comparison.json').read_text())
    result = validate_report(report)
    assert json.loads((directory/'latest-player-intelligence.json').read_text()) == report['latestIntelligence']
    slate = (directory/'real-song-recommendations.md').read_text()
    assert slate.count('\n## ') == 44 and 'Synthetic' not in slate and '★0' not in slate
    assert 'Real Recommendation Review Pending' in (directory/'owner-acceptance.md').read_text()
    print(json.dumps(dict(status='private-delivery-validated', **result)))


if __name__ == '__main__':
    main()
