"""Private all-played-chart PB experiment on the frozen R1.7.2 owner and Cohort.

No population reads, new Cohort export, TJA scan, network or database access.
Only the explicitly recorded owner Publication is read; it is never recovered.
"""
import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.dont_write_bytecode=True


def main():
    parser=argparse.ArgumentParser()
    for key in ('prior','center','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve()
    if out.is_relative_to(args.center.resolve()) or out.is_relative_to(ROOT):raise ValueError('Private output must be outside source/business trees')
    os.umask(0o077);out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard,file_hash
    install_readonly_guard(out)
    from scripts.recommendation_pilot.real_owner_review import bootstrap,digest
    from scripts.recommendation_pilot.inputs_r171 import pin_inputs
    prior_hash=file_hash(args.prior)
    prior=json.loads(args.prior.read_text())
    frozen_models_hash=digest(prior['runs'])
    resources=out/'inputs';manifest=pin_inputs(args.prior.parent/'inputs',resources)
    bootstrap(resources,out)
    from scripts.recommendation_pilot.evaluate_r16 import capture_frozen
    from scripts.recommendation_pilot.evidence_r17 import _cutoff
    from taiko_store.publication import PublicationStore
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc,score_estimator as estimator
    from taiko_bot.recommendation_pilot.pb_prediction_r173 import candidates,CorePBSession
    from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare,run_pb_models,render_pb
    from taiko_bot.recommendation_pilot.six_dimension import build_reference,chart_feature,match
    from sakura_taiko_core.recommendation.estimator import _estimate_with_profile
    source=prior['source'];meta=source['player']
    store=PublicationStore(args.center/'userdata',meta['playerId'])
    current,captured=capture_frozen(store,meta)
    assert digest(current)==prior['latestIntelligence']['fingerprint']
    candidates_,rejected=candidates(prior['latestIntelligence']['scoreIndex'],prior['authority'],prior['titles'])
    now=datetime.now(timezone.utc);cutoff=_cutoff(meta)
    stats,songs,table=calc.build_all_stats_from_records(current['songs'],json_path=resources/'songs/rating_structured_with_ids.json')
    defaults,_=calc.identity_inputs()
    reference=build_reference(stats,basis='rating',default_ids=defaults)
    features={(s['id'],s['level']):chart_feature(s) for s in songs.values()}
    technical={}
    for mode,run in prior['runs'].items():
        for rows in run['localPreferred']['models'].values():
            for row in rows:
                evidence=(row.get('reviewDetails') or {}).get('technical') or {}
                scope=evidence.get('currentEvidenceScope') or {}
                if (scope.get('scoreRevision')==meta['scoreSha256']
                        and scope.get('currentFingerprint')==digest(current)):
                    chart=f"song:{row['song_id']}:course:{row['level']}"
                    technical.setdefault(chart,{})[mode]=evidence
    print(json.dumps(dict(stage='inputs',candidates=len(candidates_),rejected=len(rejected))),flush=True)
    session=CorePBSession(current['songs'],calculator=calc,estimator=estimator)
    scope=dict(profile=digest(current),region='CN',catalogRevision=source['catalogRevision'],
        scoreRevision=meta['scoreSha256'],portfolioRevision=digest(current))
    rows=[];parity=[];started=time.monotonic()
    # Bounded identity-diverse parity against the official host builder, including
    # an existing focus chart. No alternate predictor or changed Core formulas.
    parity_ids={r['canonicalChartId'] for r in candidates_ if r['level'] in (4,5)}
    parity_ids=set(sorted(parity_ids)[:2]) | ({'song:1304:course:4'} & parity_ids)
    for index,row in enumerate(candidates_,1):
        try:
            prediction=session.predict(row,scope=scope,feature_cutoff=cutoff,as_of=now)
        except (ValueError,KeyError,TypeError,ArithmeticError) as error:
            prediction=dict(status='unavailable',reasonCodes=['core_error:'+type(error).__name__],evidence=None)
        row['prediction']=prediction
        row['sixDimensionMatch']=match(reference,features.get((row['song_id'],row['level'])),table)
        evidence=technical.get(row['canonicalChartId'],{})
        row['technical']=dict(status='available_scoped_context' if evidence else 'unknown',
            byMode=evidence,verifiedPersonalMismatch=None,
            interpretation='Existing dimension-training context is not a PB veto or proven personal technique; unknown remains unknown')
        row=prepare(row,prior['selectedEvidence'].get(row['canonicalChartId']),now)
        rows.append(row)
        if row['canonicalChartId'] in parity_ids:
            original=estimator.build_score_estimator_profile(current['songs'],exclude_song_id=row['song_id'],exclude_level=row['level'])
            cached,_=session.profile_for(row['song_id'],row['level'])
            assert original.samples==cached.samples
            assert original.stable_profile==cached.stable_profile and original.pb_profile==cached.pb_profile
            expected=_estimate_with_profile(original,row['song_id'],row['level'],today=now.date())
            actual=_estimate_with_profile(cached,row['song_id'],row['level'],today=now.date())
            assert asdict(expected)==asdict(actual)
            parity.append(dict(canonicalChartId=row['canonicalChartId'],sameProfilesSamplesAndPrediction=True))
        if index%50==0:print(json.dumps(dict(stage='predicted',done=index,total=len(candidates_),seconds=round(time.monotonic()-started,1))),flush=True)
    result=run_pb_models(rows)
    sensitivity={str(t):run_pb_models(rows,strong_ess=t) for t in (10,60)}
    sensitivity_summary={}
    for threshold,run in sensitivity.items():
        sensitivity_summary[threshold]={}
        for model in ('M1','M2','M3'):
            base=[r['canonicalChartId'] for r in result['models'][model]]
            changed=[r['canonicalChartId'] for r in run['models'][model]]
            sensitivity_summary[threshold][model]=dict(added=[c for c in changed if c not in base],
                removed=[c for c in base if c not in changed],rankChanged=sum(c in base and base.index(c)!=i for i,c in enumerate(changed)))
    ess=[r['cohort']['effectiveSampleSize'] for r in rows if isinstance(r['cohort'].get('effectiveSampleSize'),(int,float))]
    counts=dict(allScoreCharts=len(prior['latestIntelligence']['scoreIndex']),
        allPlayedPositivePB=sum(type(v.get('pb')) is int and v['pb']>0 for v in prior['latestIntelligence']['scoreIndex'].values()),
        pbCandidates=len(rows),candidateExclusions=dict(Counter(r['reason'] for r in rejected)),
        predictionSucceeded=sum(r['prediction']['status']=='available' for r in rows),
        predictionFailed=sum(r['prediction']['status']!='available' for r in rows),
        predictionFailureReasons=dict(Counter(k for r in rows if r['prediction']['status']!='available' for k in r['prediction']['reasonCodes'])),
        predictionFailurePrimaryReasons=dict(Counter(r['prediction']['reasonCodes'][0] for r in rows if r['prediction']['status']!='available')),
        noPredictedImprovement=sum('no_predicted_pb_headroom' in r['reasonCodes'] for r in rows),
        cohortEligible=sum(r['cohort']['grade']!='unavailable' for r in rows),
        cohortQuality=dict(Counter(r['cohort']['grade'] for r in rows)),
        ess=dict(count=len(ess),minimum=min(ess,default=None),maximum=max(ess,default=None),
            below3=sum(e<3 for e in ess),from3To10=sum(3<=e<10 for e in ess),from10To30=sum(10<=e<30 for e in ess),
            from30To60=sum(30<=e<60 for e in ess),atLeast60=sum(e>=60 for e in ess)),
        rejectionReasons=dict(Counter(reason for r in rows for a in (r['dailyAction'],r['challengeAction']) if a
            for reason in a['actionability']['reasonCodes'])),
        technicalContextCharts=sum(r['technical']['status']!='unknown' for r in rows),
        sixDimensionMatchCharts=sum(r['sixDimensionMatch'] is not None for r in rows))
    for model,selected in result['models'].items():
        assert len(selected)<=20 and len({r['canonicalChartId'] for r in selected})==len(selected)
        a=[r for r in selected if r['group']=='A']
        assert sum(r['actionability']['readiness']=='ready_now' for r in a)*2>=len(a)
        for row in selected:
            assert row['currentPB']<row['selectedAction']['targetScore']<=row['prediction']['scoreCeiling']
            assert row['prediction']['evidence']['prediction']['targetIdentityExcluded']
    assert digest(prior['runs'])==frozen_models_hash
    assert file_hash(args.prior)==prior_hash
    _,again=capture_frozen(store,meta);assert again['scoreSha256']==meta['scoreSha256']
    report=dict(schema='bot-r1.7.3-pb-comparison/1',generatedAt=now.isoformat(),
        source=dict(priorReportSha256=prior_hash,priorModelsSha256=frozen_models_hash,
            player=captured,publicInputs=manifest,localSnapshotRevision=source['localSnapshotRevision'],
            publicSourceInputs=source['publicInputManifest'],currentFingerprint=digest(current),
            cohortRegenerated=False,publicationReadMode='exact-R1.7.2-immutable-publication',
            allModelsShareInput=True),coverage=counts,models=result['models'],audit=result['audit'],
        fullCandidates=rows,excludedCandidates=rejected,coreParity=parity,
        essSensitivity=sensitivity_summary,
        validation=dict(codeValidation='Pending targeted tests',realRecommendationReview='Pending',ownerDecision=None,
            unchangedR172Models=True,unchangedR172Report=True,targetSelfExcluded=True,priorityRatioPassed=True),
        limitations=[
            'M0 + PB is a new independent personal-prediction baseline; it is not a modification of production M0.',
            'Official Core predicts courses 4 and 5 only; other played courses remain in coverage with explicit unsupported status.',
            'Core ceiling assumes 35 roll hits/sec; it is not the absolute physical maximum. Existing PB above this ceiling is not erased.',
            'Stable and PB estimates are personal model estimates, not next-play success probabilities or guaranteed improvements.',
            'ESS 30 ranking tier and 5,000/1,000-point gain bins are experimental. ESS 10/60 sensitivity is reported, not evidence of superior recommendations.',
            'Cohort may only add a ranking caution for sufficiently supported outlying targets; it never replaces a personal score or confers Ready-Now.',
            'M3 reuses scoped structural context and six-dimension matching. Dimension-training vetoes are not automatically PB vetoes; unknown personal technique stays unknown.',
            'Frozen R1.7.2 owner, catalog and Cohort reused; no claim that later score updates are included.',
            'Owner decision pending. Existing25 reviews were not overwritten, recounted or used to claim generalization.' ])
    path=out/'pb-comparison.json';path.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n');path.chmod(0o600)
    for model,selected in result['models'].items():(out/(model+'-pb-bot-preview.txt')).write_text(render_pb(selected)+'\n')
    (out/'coverage.json').write_text(json.dumps(counts,ensure_ascii=False,indent=2)+'\n')
    from scripts.recommendation_pilot.render_r173 import render_markdown
    (out/'pb-recommendations.md').write_text(render_markdown(report))
    print(json.dumps(dict(stage='complete',coverage=counts,models={k:len(v) for k,v in result['models'].items()},parity=len(parity)),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
