"""Publish only the explicitly synthetic report; never export a real player's rows."""
import argparse
import hashlib
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('report', type=Path)
parser.add_argument('destination', type=Path)
args = parser.parse_args()
raw = args.report.read_bytes()
report = json.loads(raw)
if report['status'] != 'candidate-synthetic-validation-only':
    raise SystemExit('Only synthetic comparison reports may be committed')
summary = {k: v for k, v in report.items() if k not in ('ownerReview', 'comparisons')}
summary['fullReportSha256'] = hashlib.sha256(raw).hexdigest()
summary['fullReportBytes'] = len(raw)
summary['cases'] = report['comparisons']
summary['m0UnchangedCases'] = sum(x['m0Unchanged'] for x in report['comparisons'])
summary['m2OrderChangedCases'] = sum(x['m2OrderChanged'] for x in report['comparisons'])
summary['m3PracticeTargetCount'] = sum(x['m3PracticeTargets'] for x in report['comparisons'])
args.destination.mkdir(parents=True, exist_ok=True)
(args.destination / 'comparison-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
reviews = []
for entry in report['ownerReview']:
    case = entry['case']
    views = {}
    for model, rows in case['outputs'].items():
        views[model] = [{key: row.get(key) for key in ('song_id', 'level', 'title', 'score', 'target_key',
                         'target_score', 'practice_target_score')} | {
                         'cohortMedian': row.get('cohort', {}).get('scoreQ50'),
                         'cohortQ75': row.get('cohort', {}).get('scoreQ75')} for row in rows[:5]]
    reviews.append(dict(caseKey=entry['caseKey'], caseId=case['caseId'], condition=case['condition'],
                        status=entry['status'], review=entry['review'], top5=views))
(args.destination / 'owner-review-preview.json').write_text(json.dumps(reviews, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({k: summary[k] for k in ('caseCount','m0UnchangedCases','m2OrderChangedCases','m3PracticeTargetCount')}))
