"""Validate final derived PB outputs without recomputing scores or Cohort."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True


def main():
    parser=argparse.ArgumentParser()
    for key in ('report','prior','qa'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    report=json.loads(args.report.read_text())
    manifest=json.loads((args.qa/'manifest.json').read_text())
    assert manifest['exitCode']==manifest['wrapperExitCode']==0
    log=(args.qa/'output.log').read_bytes()
    assert sha256(log).hexdigest()==manifest['log']['sha256']
    test_summary=next(json.loads(line) for line in log.decode().splitlines() if line.startswith('{"testsRun":'))
    assert test_summary['failures']==test_summary['errors']==test_summary['guardViolations']==0
    h=sha256()
    with args.prior.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
    assert h.hexdigest()==report['source']['priorReportSha256']
    from taiko_bot.recommendation_pilot.pb_recommendation_r173 import run_pb_models
    from taiko_bot.recommendation_pilot.pb_bot_r173 import bound_rows
    from taiko_bot.recommendation_pilot.actionability import evaluate
    from scripts.recommendation_pilot.render_r173 import render_markdown
    result=run_pb_models(report['fullCandidates'])
    assert result['models']==report['models'] and result['audit']==report['audit']
    assert len({r['canonicalChartId'] for r in report['fullCandidates']})==len(report['fullCandidates'])
    now=datetime.fromisoformat(report['generatedAt'])
    actions=0
    for model,rows in report['models'].items():
        assert len(rows)<=20
        a=[r for r in rows if r['group']=='A']
        assert 2*sum(r['actionability']['readiness']=='ready_now' for r in a)>=len(a)
        for row in rows:
            action=row['selectedAction'];p=row['prediction']
            assert row['currentPB']<action['targetScore']<=p['scoreCeiling']
            assert action['targetScore'] in (p['stableScoreEstimate'],p['predictedPB'])
            assert evaluate(action['action'],p['evidence'],as_of=now)==action['actionability']
            assert p['evidence']['prediction']['targetIdentityExcluded'] is True
            actions+=1
    report['validation'].update(codeValidation='Code Validation Passed',
        targetedTests=test_summary,qaUnit=manifest['runId'],validatedDisplayedActions=actions,
        finalModelsReproducedFromFrozenPredictions=True,realRecommendationReview='Pending',ownerDecision=None)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    (args.report.parent/'pb-recommendations.md').write_text(render_markdown(report))
    (args.report.parent/'validation.json').write_text(json.dumps(report['validation'],ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(validation=report['validation'],models={k:{kk:vv for kk,vv in v.items() if kk!='fullPoolOrder'} for k,v in report['audit'].items()},essSensitivity=report['essSensitivity']),ensure_ascii=False))


if __name__=='__main__':main()
