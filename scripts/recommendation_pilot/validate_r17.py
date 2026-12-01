"""Validate a completed private R1.7 delivery; no business-data or network access."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
from taiko_bot.recommendation_pilot.actionability import target_hash


def validate_report(report):
    latest = report['latestIntelligence']
    assert report['source']['player']['scoreSha256'] == latest['scoreRevision']
    assert report['source']['player']['publication'] == latest['publication']
    assert report['snapshots'][-1]['intelligence']['fingerprint'] == latest['fingerprint']
    assert report['status']['ownerReview'] == 'Real Recommendation Review Pending'
    assert report['status']['ownerDecision'] is None
    expected_modes = {'goku','jinya','full_combo','dondaful','six:rating','six:stamina',
        'six:speed','six:rhythm','six:complex','six:accuracy_power','six:daigouryoku'}
    assert set(report['runs']) == expected_modes
    total, personal, priority_count = 0, set(), 0
    for mode, run in report['runs'].items():
        originals = {canonical(row):row for row in run['evaluatedModels']['M0']}
        originals.update({canonical(row):row for row in run['models']['M0']})
        for model in ('M0','M1','M2','M3'):
            rows = run['models'][model]
            assert len(rows) <= 20
            assert len({canonical(row) for row in rows}) == len(rows)
            for row in rows:
                chart = canonical(row)
                detail = report['rowDetails'][mode][chart]
                assert detail['title'] and 'Synthetic' not in detail['title']
                assert detail['star'] is not None
                if detail['availability'] != 'active':
                    assert all(canonical(a)!=chart for a in run['audit'][model]['priority'])
                    assert detail['classificationByModel'][model]['group'] is None
                score = latest['scoreIndex'].get(chart, {}).get('pb')
                assert row.get('score') == score, (mode, model, chart, 'current PB mismatch')
                assert row.get('target_score') == originals[chart].get('target_score')
                total += 1
            priority = run['audit'][model]['priority']
            assert {canonical(row) for row in priority} <= {canonical(row) for row in rows}
            assert sum(row['actionability']['readiness']=='ready_now' for row in priority)*2 >= len(priority)
            for row in priority:
                assert row['actionability']['readiness'] in ('ready_now','reasonable_stretch')
                assert row['action']['scoreRevision'] == latest['scoreRevision']
                assert row['action']['targetHash'] == target_hash(row['action'])
                assert row['target_score'] == row['action']['target_score']
            priority_count += len(priority)
        for chart, detail in report['rowDetails'][mode].items():
            context = detail.get('personalPrediction')
            if context:
                assert context['action']['scoreRevision'] == latest['scoreRevision']
                assert context['action']['profile'] == latest['fingerprint']
                assert context['evidence']['prediction']['targetIdentityExcluded'] is True
                personal.add(chart)
    cases = report['detailedCases']
    history = {c['canonicalChartId'] for c in report['historicalCases']}
    assert len(history) == 25
    assert 8 <= len(cases) <= 12
    assert len({c['chart'] for c in cases}) == len(cases)
    assert not {c['chart'] for c in cases} & history
    assert all(c['caseId'] and c['exactReviewKey'] for c in cases)
    for key in ('oldPlayerEvidenceReused','oldOwnerVetoesReused','oldPredictionEvidenceReused'):
        assert report['evidenceDiagnostics'][key] is False
    return dict(modes=len(report['runs']), displayedRows=total, latestPersonalCharts=len(personal),
        priorityActions=priority_count, newDetailedCases=len(cases), historicalCases=len(history))


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('directory',type=Path)
    args=parser.parse_args(); directory=args.directory.resolve()
    if directory.is_relative_to(ROOT):
        raise ValueError('Private results must be outside repository')
    assert directory.stat().st_mode & 0o777 == 0o700
    files=('comparison.json','latest-player-intelligence.json','score-update-diff.md','before-after.md',
        'real-song-recommendations.md','detailed-score-analysis.md','owner-acceptance.md','limitations.md','aggregate.json')
    for name in files:
        path=directory/name
        assert path.is_file() and path.stat().st_size>0
        assert path.stat().st_mode & 0o777 == 0o600
    report=json.loads((directory/'comparison.json').read_text())
    result=validate_report(report)
    assert json.loads((directory/'latest-player-intelligence.json').read_text()) == report['latestIntelligence']
    slate=(directory/'real-song-recommendations.md').read_text()
    assert slate.count('\n## ')==44
    assert 'Synthetic' not in slate
    print(json.dumps(dict(status='private-delivery-validation-passed',**result)))


if __name__=='__main__':
    main()
