"""Targeted frozen-baseline, B4, leakage and primary timeline parity checks."""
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
    for name in ('report','prior','qa','tja-root','v1-report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard,file_hash
    install_readonly_guard(args.report.parent)
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(args.prior.parent/'inputs',args.report.parent)
    from scripts.recommendation_pilot.evaluate_r18 import digest
    from scripts.recommendation_pilot.render_r18 import write_review
    from taiko_bot.recommendation_pilot.actionability_r18 import evaluate
    from taiko_bot.recommendation_pilot.actionability import evaluate as original_evaluate
    from taiko_bot.recommendation_pilot.personal_rhythm_r18 import split_family
    from taiko_bot.recommendation_pilot import v2_prediction_r18
    from taiko_bot.recommendation_pilot import scoring_r18
    from taiko_bot.recommendation_pilot.technical_features_r13 import _selected,_timeline
    from taiko_bot.recommendation_pilot.training_value import select_unbranched_section
    from taiko_bot.recommendation_pilot.cross_validation_r18 import compare
    report=json.loads(args.report.read_text());prior=json.loads(args.prior.read_text())
    manifest=json.loads((args.qa/'manifest.json').read_text());log=(args.qa/'output.log').read_bytes()
    assert manifest['exitCode']==manifest['wrapperExitCode']==0 and sha256(log).hexdigest()==manifest['log']['sha256']
    tests=next(json.loads(line) for line in log.decode().splitlines() if line.startswith('{"testsRun":'))
    assert tests['testsRun']>0 and tests['failures']==tests['errors']==tests['guardViolations']==0
    assert file_hash(args.prior)==report['source']['pbReportSha256']
    assert digest(prior['models'])==report['source']['frozenModelsSha256']==digest(report['baselineModels'])
    cross={r['canonicalChartId']:r for r in report['crossValidation']['rows']}
    assert len(cross)==report['coverage']['crossValidation']['union']
    for c in cross.values():assert compare(c['models']['V1'],c['models']['V2'])==c
    v2_source=report['source']['v2']
    assert report['scoringReference']['rollSpeedIPS']==scoring_r18.ROLL_SPEED_IPS==20
    assert file_hash(Path(scoring_r18.__file__))==report['scoringReference']['implementationSha256']
    assert all(report[k]['controls']['sameCourseAndStar'] is False for k in ('personalRhythmProfile','v2PersonalRhythmProfile'))
    assert file_hash(Path(v2_prediction_r18.__file__))==v2_source['implementationSha256']
    assert file_hash(args.report.parent/'inputs/songs/constants_id_v2.csv')==v2_source['datasetSha256']
    for c in cross.values():
        p=c['models']['V2']['modelSpecificEvidence']
        assert all(m['referenceRollSpeedIPS']==20 for m in c['models'].values())
        assert c['models']['V1']['referenceScoreCeiling']==p.get('referenceScoreCeiling')
        if p.get('status')!='available':continue
        provenance=p['provenance'];train=set(provenance['trainingFamilies'])
        assert p['familyId'] not in train and all(split_family(f)=='train' for f in train)
        neighbors=provenance['neighborEvidence']
        assert 6<=len(neighbors)<=24 and len({n['familyId'] for n in neighbors})==len(neighbors)
        assert all(n['familyId'] in train and n['distance']<=1 for n in neighbors)
        assert 0<p['stableScoreEstimate']<=p['predictedPB']<=p['scoreCeiling']
    for row in report['independentHoldout']['rows']:
        assert split_family(row['familyId'])=='holdout'
        assert row['residual']==row['actualPB']-row['predictedPB']
    # Every historical M0–M3 action still has the exact original result after
    # factoring out the registration argument. No baseline output is rewritten.
    prior_rows={r['canonicalChartId']:r for r in prior['fullCandidates']}
    v1_artifact=json.loads(args.v1_report.read_text())
    assert file_hash(args.v1_report)==report['source']['v1']['artifactSha256']
    assert v1_artifact['rollSpeedIPS']==20 and v1_artifact['hostParity']
    assert file_hash(ROOT/'scripts/recommendation_pilot/predict_v1_r18.py')==v1_artifact['source']['implementationSha256']
    assert file_hash(ROOT/'packages/sakura-taiko-core/core/recommendation/estimator.py')==v1_artifact['source']['coreSha256']
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import _chart_resolver
    resources=args.prior.parent/'inputs/songs'
    resolve=_chart_resolver(resources/'taiko_goku_onis.json',resources/'song_data.json')
    for chart,c in cross.items():
        row=prior_rows[chart];original=v1_artifact['predictions'][chart];v1=c['models']['V1']['modelSpecificEvidence']
        assert all(v1.get(k)==original.get(k) for k in ('stableScoreEstimate','predictedPB','scoreCeiling','evidence'))
        reference=scoring_r18.score_ceiling(resolve(row['song_id'],row['level'],row['title']))
        assert all(m['referenceScoreCeiling']==reference for m in c['models'].values())
    parity=0
    for items in prior['models'].values():
        for r in items:
            a=r['selectedAction'];e=prior_rows[r['canonicalChartId']]['prediction']['evidence']
            assert original_evaluate(a['action'],e,as_of=datetime.fromisoformat(a['actionability']['asOf']))==a['actionability']
            parity+=1
    actions=0;now=datetime.fromisoformat(report['generatedAt'])
    for chart,variants in report['fusion']['decisions'].items():
        c=cross[chart]
        for d in variants.values():
            assert d['successProbability'] is None
            if d['confidence']=='Low':assert all(t['executableTarget'] is None for t in d['targets'].values())
            if d['confidence']!='High':assert d['targets']['pb_challenge']['executableTarget'] is None
            for kind,t in d['targets'].items():
                if t['executableTarget'] is None:continue
                model=c['models'][t['sourceModel']];target=t['executableTarget'];a=t['action'];p=model['modelSpecificEvidence']
                assert target==model['stableScoreEstimate' if kind=='stable' else 'predictedPB']
                assert c['personalPB']<target<=min(model['scoreCeiling'],model['referenceScoreCeiling']) and not t['reasons']
                assert evaluate(a['action'],p['evidence'],as_of=now)==a['actionability']
                assert a['actionability']['readiness'] in ('ready_now','reasonable_stretch')
                if t['crossesQ25ToQ75']:
                    assert d['confidence']=='High' and c['state']=='both_agree'
                actions+=1
    for kinds in report['fusion']['models'].values():
        for rows in kinds.values():
            assert len(rows)<=20 and len({r['familyId'] for r in rows})==len(rows)
            a=[r for r in rows if r['group']=='A']
            assert sum(r['actionability']['readiness']=='ready_now' for r in a)*2>=len(a)
    for g in list(report['personalRhythmProfile']['groups'].values())+list(report['v2PersonalRhythmProfile']['groups'].values()):
        train={r['familyId'] for r in g['trainObservations']};test={r['familyId'] for r in g['holdoutObservations']}
        assert not train&test
        for row in g['trainObservations']+g['holdoutObservations']:
            assert row['familyId'] not in row['matchedControlFamilies']
    # Independent existing R1.3 timed reader, which also verifies Core bars.
    chart='song:1096:course:5';r=report['rhythm'][chart];source=report['source']['tjaSources'][chart]
    path=args.tja_root/source['relativePath'];raw=path.read_bytes();assert sha256(raw).hexdigest()==source['sha256']
    try:text=raw.decode('utf-8-sig')
    except UnicodeDecodeError:text=raw.decode('cp932')
    header,selected=_selected(text,'Edit');section=select_unbranched_section(text,'Edit')
    bars,hits,tempo,ignored=_timeline(header,selected,section)
    assert len(hits)==r['noteCount']==826 and len(bars)==r['measureCount']
    assert max(abs(hit-event['seconds']) for hit,event in zip(hits,r['events']))<1e-6
    assert max(abs(bar['endSeconds']-other['endSeconds']) for bar,other in zip(bars,r['measures']))<1e-6
    report['validation'].update(codeValidation='Code Validation Passed',targetedTests=tests,qaUnit=manifest['runId'],
        validatedExecutableActions=actions,frozenM0M1M2M3Unchanged=True,
        originalB4FrozenActionParity=parity,v2TrainHoldoutDisjoint=True,
        residualMatchingCourseStarUnrestricted=True,referenceRollSpeedIPS=20,
        allV1V2PredictionsRecomputedAt20IPS=True,referenceCeilingsRecomputed=True,
        v2HoldoutFamilies=report['independentHoldout']['families'],v2SourceAndDatasetBound=True,
        nekoTimelineParity='All 826 hit times and all measure end times match existing R1.3 reader <1us',
        holdoutFamilyDisjoint=True,ownerDecision=None,realSongOwnerReview='Pending')
    args.report.write_text(json.dumps(report,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
    (args.report.parent/'validation.json').write_text(json.dumps(report['validation'],ensure_ascii=False,indent=2)+'\n')
    write_review(report,args.report.parent)
    print(json.dumps(report['validation'],ensure_ascii=False))


if __name__=='__main__':main()
