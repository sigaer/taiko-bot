"""Full R1.9 offline integration; frozen predictions, Cohort and mapped TJA only."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True


def main():
    parser=argparse.ArgumentParser()
    for name in ('predictions','pb-report','historical','mapping','tja-root','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--rhythm-cache',type=Path)
    args=parser.parse_args();out=args.output.resolve();os.umask(0o077)
    if out.is_relative_to(ROOT) or out.is_relative_to(Path('/home/sigaer/taiko')) or out.is_relative_to(args.tja_root.resolve()):
        raise ValueError('private external output required')
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard,file_hash
    install_readonly_guard(out)
    def guard(event,values):
        if event=='open' and isinstance(values[0],(str,bytes)):
            path=Path(os.fsdecode(values[0])).resolve()
            if 'userdata' in path.parts or 'secrets' in path.parts or str(path).startswith('/etc/taiko'):
                raise PermissionError('integration consumes derived snapshots only')
    sys.addaudithook(guard)
    from scripts.recommendation_pilot.real_owner_review import bootstrap,digest
    resources=args.pb_report.parent/'inputs';bootstrap(resources,out)
    from sakura_taiko_core.parser.tja_mapping import normalize_song_tja_mapping
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import _chart_resolver
    from taiko_bot.recommendation_pilot.rhythm_features_r19 import pipeline
    from taiko_bot.recommendation_pilot.residual_r19 import ResidualCalibration,summarize_bias
    from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RhythmProfile,combine
    from taiko_bot.recommendation_pilot.target_engine_r19 import select_targets,VARIANTS
    from taiko_bot.recommendation_pilot.ranking_r19 import rank
    from taiko_bot.recommendation_pilot.intelligence_r19 import metrics,context_for,number
    hashes={str(p):file_hash(p) for p in (args.predictions,args.pb_report,args.historical,args.mapping)}
    artifact=json.loads(args.predictions.read_text());prior=json.loads(args.pb_report.read_text())
    historical=json.loads(args.historical.read_text())
    assert artifact['source']['hashes'][str(args.pb_report)]==hashes[str(args.pb_report)]
    assert historical['source']['pbReportSha256']==hashes[str(args.pb_report)]
    rows=deepcopy(prior['fullCandidates']);predictions=artifact['predictions']
    assert set(predictions)=={r['canonicalChartId'] for r in rows}
    samples={n:{r['canonicalChartId']:r for r in rs} for n,rs in artifact['samples'].items()}
    for row in rows:
        chart=row['canonicalChartId'];row['familyId']=samples['V1'][chart]['familyId'];row['scoreCeiling']=artifact['ceilings'].get(chart)
    config=json.loads((resources/'songs/rating_structured_with_ids.json').read_text())
    features={(int(r['id']),int(r['level'])):r for r in config['songs'].values() if r.get('id') and r.get('level')}
    resolve=_chart_resolver(resources/'songs/taiko_goku_onis.json',resources/'songs/song_data.json')
    metadata={(r['song_id'],r['level']):resolve(r['song_id'],r['level'],r['title']) for r in rows}
    mapping=normalize_song_tja_mapping(json.loads(args.mapping.read_text()))
    if args.rhythm_cache:
        cached=json.loads(args.rhythm_cache.read_text())
        assert cached['source']['hashes'][str(args.mapping)]==hashes[str(args.mapping)]
        assert cached['source']['hashes'][str(args.pb_report)]==hashes[str(args.pb_report)]
        rhythm,sources,coverage=cached['rhythm'],cached['source']['tjaSources'],cached['coverage']['rhythm']
        import shutil
        shutil.copyfile(args.rhythm_cache.parent/'rhythm-sequences.jsonl.gz',out/'rhythm-sequences.jsonl.gz')
        coverage=dict(coverage,reusedVerifiedArtifact=file_hash(args.rhythm_cache),newExtractions=0)
        del cached
    else:
        rhythm,sources,coverage=pipeline(rows,features,metadata,mapping,args.tja_root,out)
    from taiko_bot.recommendation_pilot.rhythm_features_r19 import normalize_groups
    for structure in rhythm.values():normalize_groups(structure)
    # True Core six-dimensional requirements at fixed .98 accuracy, independent
    # of target/player scores. Do not label raw constants or density as dimensions.
    from taiko_bot.recommendation_pilot.six_dimension import chart_feature
    from sakura_taiko_core.recommendation.target_score import required_dims_for_target_accuracy
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import load_rating_support
    _,_,table=load_rating_support(resources/'songs/rating_structured_with_ids.json')
    demands={}
    for row in rows:
        feature=chart_feature(features.get((row['song_id'],row['level']),{}))
        demands[row['canonicalChartId']]=required_dims_for_target_accuracy(feature=feature,target_accuracy=.98,const_table=table) if feature else None
    for model in ('V1','V2'):
        for sample in samples[model].values():
            sample['features'].update(demands[sample['canonicalChartId']] or {k:None for k in ('big_song','stamina','speed','accuracy_power','rhythm','complex')})
        for context in artifact['contexts'].values():
            for sample in context['residualSamples'][model]:
                sample['features'].update(demands[sample['canonicalChartId']] or {k:None for k in ('big_song','stamina','speed','accuracy_power','rhythm','complex')})
        for chart,p in predictions.items():
            p[model]['sixDimensionDemand']=demands[chart];p[model]['sixDimensionReferenceAccuracy']=.98
    print(json.dumps(dict(stage='rhythm',coverage=coverage)),flush=True)
    calibrations={};profiles={};descriptions={}
    for context,c in artifact['contexts'].items():
        calibrations[context]={};profiles[context]={};descriptions[context]={}
        for model in ('V1','V2'):
            cal=ResidualCalibration(c['residualSamples'][model]);calibrations[context][model]=cal
            profiles[context][model]=RhythmProfile(cal,rhythm)
            descriptions[context][model]=dict(calibration=cal.describe(),rhythm=profiles[context][model].profile())
    now=datetime.now(timezone.utc);decisions={};quality={};fits={};evaluated={'V1':[],'V2':[]}
    for index,row in enumerate(rows,1):
        chart=row['canonicalChartId'];context=context_for(row['familyId'],artifact['protocol']['reviewedFamilies'])
        q={n:calibrations[context][n].apply(samples[n][chart]) for n in ('V1','V2')}
        fit=combine({n:profiles[context][n].match(samples[n][chart]) for n in ('V1','V2')})
        quality[chart]=q;fits[chart]=fit
        decisions[chart]={v:select_targets(row,predictions[chart],q,fit,variant=v,ceiling=row['scoreCeiling'],as_of=now) for v in VARIANTS}
        for model in ('V1','V2'):
            r=samples[model][chart];adjustment=fit['perModel'][model].get('normalizedAdjustment',0)
            corrected=q[model].get('correctedPB')
            evaluated[model].append(dict(r,correctedPB=corrected,
                rhythmCorrectedPB=max(0,min(r['scoreCeiling'],corrected+adjustment*r['scoreCeiling']))
                    if corrected is not None else None))
        if index%300==0:print(json.dumps(dict(stage='integration',done=index)),flush=True)
    models={v:{k:rank(rows,decisions,v,k) for k in ('stable','pb_challenge')} for v in VARIANTS}
    audit={}
    for variant in VARIANTS:
        ds=[d[variant] for d in decisions.values()]
        audit[variant]=dict(confidence=dict(Counter(d['confidence'] for d in ds)),
            executable={k:sum(d['targets'][k]['action'] is not None for d in ds) for k in ('stable','pb_challenge')},
            crossing={k:sum(d['targets'][k]['crossesQ25ToQ75'] for d in ds) for k in ('stable','pb_challenge')},
            crossingBlocked={k:sum('cohort_q25_to_q75_crossing_unsupported' in d['targets'][k]['reasons'] for d in ds) for k in ('stable','pb_challenge')},
            targetPositions={k:dict(Counter(d['targets'][k]['targetPosition'] for d in ds if d['targets'][k]['action'])) for k in ('stable','pb_challenge')})
    validation={}
    for model,observations in evaluated.items():
        validation[model]={}
        for split in ('train','validation','holdout'):
            selected=[r for r in observations if r['split']==split and r.get('valid')]
            common=[r for r in selected if r.get('correctedPB') is not None]
            validation[model][split]=dict(raw=metrics(selected),rawCommon=metrics(common),
                calibrated=metrics(common,'correctedPB'),rhythmCalibrated=metrics(common,'rhythmCorrectedPB'),
                bias=summarize_bias(selected,rhythm),calibratedBias=summarize_bias([dict(r,predictedPB=r['correctedPB']) for r in common],rhythm))
    # Final holdout is read here for assessment only. No later fitting or gate changes.
    ablation={k:sum(decisions[c]['Full Model']['targets'][k]['executableTarget']!=decisions[c]['V1 + V2 + Cohort']['targets'][k]['executableTarget'] for c in decisions)
              for k in ('stable','pb_challenge')}
    focus=['song:1096:course:5','song:954:course:5','song:993:course:5']
    controls={}
    criteria={'dense24':lambda r:r.get('features',{}).get('ratio24',0)>0 and r.get('features',{}).get('ratio12',0)==0,
              'ordinary16':lambda r:'ordinary_16' in r.get('groups',[]),
              'lowTransitionMixed':lambda r:'mixed_12_24' in r.get('groups',[])}
    for kind,predicate in criteria.items():
        candidates=[c for c,r in rhythm.items() if predicate(r) and r.get('eligibleForProfile') and c not in focus]
        if candidates:
            candidates.sort(key=lambda c:(rhythm[c]['features']['transitionFrequency'] if kind=='lowTransitionMixed'
                else -rhythm[c]['features']['ratio24']*rhythm[c]['features']['run24'] if kind=='dense24'
                else -rhythm[c]['features']['localDensity'],c))
            controls[kind]=candidates[0];focus.append(candidates[0])
    owner={c:dict(row=next(r for r in rows if r['canonicalChartId']==c),predictions=predictions[c],
        historical=next((r for r in historical['crossValidation']['rows'] if r['canonicalChartId']==c),None),
        historicalDecision=historical['fusion']['decisions'].get(c,{}).get('Full Model'),
        rhythm=rhythm[c],personalRhythm=fits[c],quality=quality[c],decision=decisions[c]['Full Model'],ownerDecision=None) for c in focus}
    for c,source in sources.items():
        assert file_hash(args.tja_root/source['relativePath'])==source['sha256']
    assert all(file_hash(Path(p))==h for p,h in hashes.items())
    report=dict(schema='bot-r1.9-comparison/1',generatedAt=now.isoformat(),source=dict(hashes=hashes,
        implementationHashes={str(p.relative_to(ROOT)):file_hash(p) for p in [Path(__file__),*sorted((ROOT/'taiko_bot/recommendation_pilot').glob('*r19.py'))]},
        currentFingerprint=artifact['source']['currentFingerprint'],inputRevision=artifact['inputRevision'],tjaSources=sources),
        protocol=artifact['protocol'],predictionCounts=artifact['counts'],coverage=dict(rhythm=coverage,
            generalResidual={n:dict(Counter(q[n]['status'] for q in quality.values())) for n in ('V1','V2')},
            generalKnownWithoutRhythm={n:sum(q[n]['status']!='unknown' and not rhythm[c].get('eligibleForProfile') for c,q in quality.items()) for n in ('V1','V2')},
            modelOutputs={n:sum(p[n]['status']=='available' for p in predictions.values()) for n in ('V1','V2')},
            agreement=dict(Counter(d['Full Model']['agreement']['state'] for d in decisions.values()))),
        calibration=descriptions,rhythm=rhythm,personalRhythm=fits,predictions=predictions,quality=quality,
        rows=rows,decisions=decisions,models=models,audit=audit,validationMetrics=validation,
        fullRhythmIncrement=ablation,controlCases=controls,ownerReview=owner,
        identityCorrection=dict(requested='song:954:course:5',requestedTitle='彁',
            actualRequestedTitle=next(r['title'] for r in rows if r['canonicalChartId']=='song:954:course:5'),
            resolved='song:993:course:5',evidence='pinned catalog title and historical V1 772000/V2 proxy 862300; both IDs retained'),
        historicalModels=prior['models'],historicalFull=historical['fusion']['models']['Full Model'],
        historicalConfidence=historical['fusion']['audit']['Full Model']['confidence'],
        validation=dict(codeValidation='Pending',predictionValidation='Pending',realRecommendationReview='Pending',
                        ownerDecision=None,productionDefaultsChanged=False,cohortRebuilt=False,fullCatalogScan=False))
    (out/'comparison.json').write_text(json.dumps(report,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
    print(json.dumps(dict(stage='complete',coverage=report['coverage'],audit=audit,increment=ablation,
                         focus={c:dict(title=x['row']['title'],confidence=x['decision']['confidence'],targets={k:t['executableTarget'] for k,t in x['decision']['targets'].items()}) for c,x in owner.items()}),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
