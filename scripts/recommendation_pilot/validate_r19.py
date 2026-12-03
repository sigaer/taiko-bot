"""Directional R1.9 integration assertions on actual derived results."""
import argparse
from collections import Counter
from datetime import datetime
import gzip
import gc
from hashlib import sha256
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True


def main():
    parser=argparse.ArgumentParser()
    for key in ('report','predictions','prior','historical','qa','tja-root'):
        parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    for path in list((ROOT/'scripts/recommendation_pilot').glob('*r19.py'))+list((ROOT/'taiko_bot/recommendation_pilot').glob('*r19.py')):
        compile(path.read_text(),str(path),'exec')
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard,file_hash
    install_readonly_guard(args.report.parent)
    from scripts.recommendation_pilot.real_owner_review import bootstrap,digest
    bootstrap(args.prior.parent/'inputs',args.report.parent)
    from taiko_bot.recommendation_pilot.intelligence_r19 import partition,context_for,bucket,allowed_family,family_summary
    from taiko_bot.recommendation_pilot.actionability import evaluate as b4
    from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import _chart_resolver
    from sakura_taiko_core.recommendation.estimator import score_target_tolerance
    # Check historical baselines first, then release their large debug payloads.
    # Keeping all four reports plus a JSON serialization in memory exceeds QA's
    # bounded working set even though the validation itself needs little state.
    prior=json.loads(args.prior.read_text())
    prior_digest=digest(prior['models']);historical_actions=0
    source_rows={r['canonicalChartId']:r for r in prior['fullCandidates']}
    for group in prior['models'].values():
        for row in group:
            action=row['selectedAction'];e=source_rows[row['canonicalChartId']]['prediction']['evidence']
            assert b4(action['action'],e,as_of=datetime.fromisoformat(prior['generatedAt']))==action['actionability']
            historical_actions+=1
    del prior,source_rows,group,row,action,e
    historical=json.loads(args.historical.read_text())
    historical_digest=digest(historical['fusion']['models']['Full Model'])
    del historical
    gc.collect()
    print('Frozen historical outputs and original B4 checked.',flush=True)
    report=json.loads(args.report.read_text());pred=json.loads(args.predictions.read_text())
    manifest=json.loads((args.qa/'manifest.json').read_text());log=(args.qa/'output.log').read_bytes()
    assert manifest['exitCode']==manifest['wrapperExitCode']==0
    assert sha256(log).hexdigest()==manifest['log']['sha256']
    tests=next(json.loads(line) for line in log.decode().splitlines() if line.startswith('{"testsRun":'))
    assert tests['testsRun']>=50 and tests['failures']==tests['errors']==tests['guardViolations']==0
    for artifact in (report,pred):
        for path,h in artifact['source']['hashes'].items():assert file_hash(Path(path))==h
        for path,h in artifact['source']['implementationHashes'].items():assert file_hash(ROOT/path)==h
    assert prior_digest==digest(report['historicalModels'])
    assert historical_digest==digest(report['historicalFull'])
    rows={r['canonicalChartId']:r for r in report['rows']};reviewed=pred['protocol']['reviewedFamilies']
    assert len(rows)==len(report['rhythm'])==len(report['decisions'])==len(pred['predictions'])==1439
    assert sum(report['coverage']['rhythm']['statuses'].values())==1439
    assert pred['protocol']['rollSpeedIPS']==20 and pred['protocol']['historicalReviewCases']==25
    assert all(x['targetPBMutationInvariant'] for x in pred['mutationOracle'])
    for group in pred['protocol']['duplicateGroups']:
        assert len({rows[c]['familyId'] for c in group})==1
    for context,c in pred['contexts'].items():
        training=set(c['trainingFamilies']);residual=set(c['residualFamilies'])
        assert all(allowed_family(f,context,reviewed) for f in training|residual)
        assert all(bucket(f,'r19-calibration-role',5)<3 for f in training)
        for model,samples in c['residualSamples'].items():
            assert all(r['familyId'] in residual for r in samples)
            description=report['calibration'][context][model]['calibration']
            fitting,selection,audit=[set(description[k]) for k in ('fittingFamilies','selectionFamilies','auditFamilies')]
            assert fitting<=training and not selection&training and not audit&training
            assert not fitting&selection and not fitting&audit and not selection&audit
    resources=args.prior.parent/'inputs/songs'
    resolve=_chart_resolver(resources/'taiko_goku_onis.json',resources/'song_data.json')
    now=datetime.fromisoformat(report['generatedAt']);actions=0;crossing_executed=0
    for chart,row in rows.items():
        context=context_for(row['familyId'],reviewed);training=set(pred['contexts'][context]['trainingFamilies'])
        assert row['familyId'] not in training
        for model,p in report['predictions'][chart].items():
            assert p['familyId']==row['familyId']
            assert all(n['familyId'] in training and n['familyId']!=row['familyId'] for n in p.get('neighborEvidence',[]))
            if model=='V2':
                assert p['stableScoreEstimate'] is None
                if p.get('evidence'):assert p['evidence']['estimate']['stableScore'] is None
            raw=p.get('predictedPB');cap=p.get('scoreCeiling')
            p['predictionResidual']=row['currentPB']-raw if type(raw) is int else None
            p['normalizedPredictionResidual']=(row['currentPB']-raw)/cap if type(raw) is int and type(cap) is int and 0<row['currentPB']<=cap else None
            p['residualEligibility']='eligible' if p['normalizedPredictionResidual'] is not None else 'unavailable_or_actual_pb_exceeds_20ips_reference'
            q=report['quality'][chart][model]
            assert row['familyId'] not in q.get('sourceFamilies',[])
            for family in q.get('sourceFamilies',[]):assert allowed_family(family,context,reviewed)
            for match in report['personalRhythm'][chart]['perModel'][model].get('matches',[]):
                assert match['familyId']!=row['familyId'] and allowed_family(match['familyId'],context,reviewed)
        metadata=resolve(row['song_id'],row['level'],row['title']);ceiling=score_ceiling(metadata) if metadata else None
        assert ceiling==row['scoreCeiling']
        for variant,d in report['decisions'][chart].items():
            if d['confidence']=='Insufficient':assert all(t['executableTarget'] is None for t in d['targets'].values())
            stable,challenge=(d['targets'][k]['executableTarget'] for k in ('stable','pb_challenge'))
            if stable is not None and challenge is not None:assert stable<challenge
            for t in d['targets'].values():
                if t['action'] is None:continue
                target=t['executableTarget'];assert row['currentPB']<target<=ceiling
                tolerance=score_target_tolerance(metadata,target,20)
                assert tolerance and tolerance['reachable']
                expected=b4(t['action']['action'],report['predictions'][chart]['V1']['evidence'],as_of=now)
                assert expected==t['action']['actionability'];actions+=1
                q25,q75=row['cohort'].get('q25'),row['cohort'].get('q75')
                if type(q25) in (int,float) and type(q75) in (int,float) and row['currentPB']<q25 and target>q75:
                    if variant in ('Full Model','V1 + V2 + Cohort'):
                        assert d['confidence']=='High' and d['personalRhythm']['status']=='Normal Performance'
                        crossing_executed+=1
    for model,kinds in report['models'].items():
        for kind,selected in kinds.items():
            assert len(selected)<=20 and len({r['familyId'] for r in selected})==len(selected)
            a=[r for r in selected if r['group']=='A']
            assert sum(r['actionability']['readiness']=='ready_now' for r in a)*2>=len(a)
            for row in selected:assert report['decisions'][row['canonicalChartId']][model]['targets'][kind]['action']==row['selectedAction']
    for chart,source in report['source']['tjaSources'].items():assert file_hash(args.tja_root/source['relativePath'])==source['sha256']
    neko=None
    with gzip.open(args.report.parent/'rhythm-sequences.jsonl.gz','rt',encoding='utf-8') as stream:
        for line in stream:
            value=json.loads(line)
            if value['canonicalChartId']=='song:1096:course:5':neko=value;break
    assert neko['noteCount']==826 and neko['measureCount']==79
    assert neko['summary']['transitions12To24']==63 and neko['summary']['transitions24To12']==92
    from taiko_bot.recommendation_pilot.technical_features_r13 import _selected,_timeline
    from taiko_bot.recommendation_pilot.training_value import select_unbranched_section
    raw=(args.tja_root/report['source']['tjaSources']['song:1096:course:5']['relativePath']).read_bytes()
    try:text=raw.decode('utf-8-sig')
    except UnicodeDecodeError:text=raw.decode('cp932')
    header,selected=_selected(text,'Edit');bars,hits,_,_=_timeline(header,selected,select_unbranched_section(text,'Edit'))
    assert max(abs(hit-event['seconds']) for hit,event in zip(hits,neko['events']))<1e-6
    assert max(abs(bar['endSeconds']-other['endSeconds']) for bar,other in zip(bars,neko['measures']))<1e-6
    # Empirical heldout interval coverage and extreme errors are descriptive only.
    diagnostics={}
    rhythm_holdout={}
    for model,samples in pred['samples'].items():
        held=[r for r in samples if r['split']=='holdout' and r['valid']]
        usable=[r for r in held if report['quality'][r['canonicalChartId']][model].get('interval')]
        covered=sum(report['quality'][r['canonicalChartId']][model]['interval'][0]<=r['actualPB']<=report['quality'][r['canonicalChartId']][model]['interval'][1] for r in usable)
        errors=sorted([dict(canonicalChartId=r['canonicalChartId'],title=rows[r['canonicalChartId']]['title'],
            actualPB=r['actualPB'],calibratedPB=report['quality'][r['canonicalChartId']][model]['correctedPB'],
            residual=r['actualPB']-report['quality'][r['canonicalChartId']][model]['correctedPB']) for r in usable],key=lambda r:r['residual'])
        diagnostics[model]=dict(count=len(usable),covered=covered,empiricalCoverage=covered/len(usable) if usable else None,
            mostOverpredicted=errors[:5],mostUnderpredicted=errors[-5:])
        rhythm_holdout[model]={}
        from taiko_bot.recommendation_pilot.personal_rhythm_r19 import GROUPS
        for group in GROUPS:
            members=[dict(r,adjustedResidual=(r['actualPB']-report['quality'][r['canonicalChartId']][model]['correctedPB'])/r['scoreCeiling'])
                for r in usable if report['rhythm'][r['canonicalChartId']].get('eligibleForProfile')
                and group in report['rhythm'][r['canonicalChartId']]['groups']]
            summary=family_summary(members,'adjustedResidual')
            training=report['calibration']['evaluation'][model]['rhythm']['groups'][group]
            tolerance=report['calibration']['evaluation'][model]['calibration']['thresholds']['strongError']
            agreement='Unknown'
            if summary['familyCount']>=5 and training['status']!='Unknown' and tolerance is not None:
                agreement=('Agrees' if abs(summary['median'])<=tolerance else 'Disagrees') if training['status']=='Normal Performance' else ('Agrees' if summary['q75']<0 else 'Disagrees')
            rhythm_holdout[model][group]=dict(finalHoldout=summary,trainingStatus=training['status'],
                trainFinalHoldoutAgreement=agreement,usedForFitting=False)
    report['validation'].update(codeValidation='Code Validation Passed',targetedTests=tests,qaUnit=manifest['runId'],
        validatedActions=actions,historicalFrozenActions=historical_actions,originalB4Unchanged=True,
        actualCeilingAndToleranceChecked=True,nekoTimelineParity='all hit and measure endpoints <1 microsecond',
        duplicateFamilyGraphVerified=True,sourceHashesVerified=True,strictFitSelectCalibrationHoldoutIsolation=True,
        finalHoldoutDiagnostics=diagnostics,finalRhythmHoldout=rhythm_holdout,executedCohortCrossings=crossing_executed,
        predictionValidation='Prediction Validation Pending',
        predictionValidationReason='Frozen PB holdout metrics reported; target usefulness and future attempts remain unvalidated. No automatic promotion from code checks.',
        realRecommendationReview='Real Recommendation Review Pending',ownerDecision=None)
    temporary=args.report.with_suffix('.json.partial')
    with temporary.open('w') as stream:
        json.dump(report,stream,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        stream.write('\n')
    temporary.replace(args.report)
    (args.report.parent/'validation.json').write_text(json.dumps(report['validation'],ensure_ascii=False,indent=2)+'\n')
    from scripts.recommendation_pilot.render_r19 import write
    write(report,args.report.parent)
    print(json.dumps(report['validation'],ensure_ascii=False))


if __name__=='__main__':main()
