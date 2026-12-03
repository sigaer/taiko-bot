"""Bounded private R1.8 replay on frozen R1.7.3 predictions and local Cohort.

No userdata/DB/network access, no population rebuild, no recursive TJA scan.
Only explicitly mapped selected charts are read. V2 is the independently
implemented, owner-authorized local PB model, evaluated on fixed holdout families.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True
FOCUS=('song:1096:course:5','song:1304:course:4','song:765:course:5',
       'song:765:course:4','song:1450:course:5','song:1419:course:4','song:463:course:4')


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def analyze_charts(rows, features, authority, mapping, tja_root, *, budget=160):
    from taiko_bot.recommendation_pilot.rhythm_patterns_r18 import extract_rhythm_patterns
    # Focus + every frozen Top20 candidate + deterministic feature-stratified
    # sample. Selection never reads residuals or the TJA contents.
    selected=[];seen=set()
    def add(chart):
        if chart not in seen and len(selected)<budget:seen.add(chart);selected.append(chart)
    for chart in FOCUS:add(chart)
    for chart in analyze_charts.priority:add(chart)
    remaining=sorted((r for r in rows if r['level'] in (4,5)),
        key=lambda r:sha256(('r18-structure-sample:'+r['canonicalChartId']).encode()).hexdigest())
    buckets={}
    for r in remaining:buckets.setdefault((r['level'],r['star']),[]).append(r['canonicalChartId'])
    while any(buckets.values()) and len(selected)<budget:
        for key in sorted(buckets):
            if buckets[key]:add(buckets[key].pop(0))
    cache={};results={};sources={}
    for chart in selected:
        song,course=map(int,chart.split(':')[1::2]);feature=features.get((song,course));entry=authority.get(f'{song}:{course}',{})
        relative=mapping.get(song)
        result=dict(status='unknown',canonicalChartId=chart,groups=[],reason='source_mapping_or_metadata_missing')
        if feature and relative and entry.get('exists') is True:
            path=(tja_root/relative).resolve()
            if path.is_relative_to(tja_root) and path.is_file():
                if path not in cache:
                    with path.open('rb') as stream:cache[path]=stream.read(2*1024*1024+1)
                raw=cache[path]
                result=extract_rhythm_patterns(raw,canonical_chart_id=chart,
                    expected_notes=int(feature['combo']),expected_level=entry['officialStar'])
                sources[chart]=dict(relativePath=relative,sha256=sha256(raw).hexdigest())
        results[chart]=result
    return results,sources,dict(chartBudget=budget,selectedCharts=len(selected),readFiles=len(cache),
        available=sum(v['status']=='available' for v in results.values()),
        unknownReasons=dict(Counter(v.get('reason') for v in results.values() if v['status']!='available')),
        groups=dict(Counter(g for v in results.values() for g in v['groups'])),
        selection='fixed focus + frozen M0-M3 Top20 union + sha256 course/star round-robin; no residual selection')


def sample_rows(rows,rhythm,features):
    samples=[]
    for r in rows:
        chart=r['canonicalChartId'];p=r['prediction'];f=features.get((r['song_id'],r['level']),{})
        bpm=[float(v) for v in re.findall(r'\d+(?:\.\d+)?',str(f.get('bpm','')))]
        samples.append(dict(canonicalChartId=chart,familyId=p.get('familyId') or 'song:'+str(r['song_id']),
            course=r['level'],star=r['star'],actualPB=r['currentPB'],predictedPB=p.get('predictedPB'),
            scoreCeiling=p.get('referenceScoreCeiling',p.get('scoreCeiling')),neighborCount=p.get('pbNeighborCount'),
            targetIdentityExcluded=p.get('status')=='available' and p.get('provenance',{}).get('targetExcludedFromCapacityAndNeighbors') is True,
            rhythm=rhythm.get(chart,dict(status='unknown',groups=[])),
            controls=dict(density=f.get('平均密度'),bpm=max(bpm) if bpm else None,stamina=f.get('体力'),speed=f.get('高速处理'),complex=f.get('复合处理'))))
    return samples


def main():
    parser=argparse.ArgumentParser()
    for key in ('pb-report','cohort-report','mapping','tja-root','output'):parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--v1-report',type=Path,required=True)
    parser.add_argument('--v2-dataset',type=Path,required=True)
    parser.add_argument('--rhythm-cache',type=Path)
    parser.add_argument('--chart-budget',type=int,default=160)
    args=parser.parse_args();out=args.output.resolve();tja_root=args.tja_root.resolve()
    if not 7<=args.chart_budget<=200:raise ValueError('bounded chart budget 7..200 required')
    if out.is_relative_to(ROOT) or out.is_relative_to(Path('/home/sigaer/taiko')) or out.is_relative_to(tja_root):raise ValueError('private external output required')
    os.umask(0o077);out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard,file_hash
    install_readonly_guard(out)
    # Explicit additional boundary: this task only consumes existing derived
    # owner artifacts; no raw player records or credentials are needed.
    def read_guard(event,values):
        if event=='open' and isinstance(values[0],(str,bytes)):
            p=Path(os.fsdecode(values[0])).resolve()
            if 'userdata' in p.parts or 'secrets' in p.parts or str(p).startswith('/etc/taiko'):
                raise PermissionError('R1.8 never reads raw userdata or configuration')
    sys.addaudithook(read_guard)
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(args.pb_report.parent/'inputs',out)
    from sakura_taiko_core.parser.tja_mapping import normalize_song_tja_mapping
    from taiko_bot.recommendation_pilot.cross_validation_r18 import compare_pool,core_output
    from taiko_bot.recommendation_pilot.personal_rhythm_r18 import build_profile,usable,residual,split_family
    from taiko_bot.recommendation_pilot.pb_fusion_r18 import run_fusion
    hashes={str(p):file_hash(p) for p in (args.pb_report,args.cohort_report,args.mapping)}
    previous=json.loads(args.pb_report.read_text());prior=json.loads(args.cohort_report.read_text())
    if previous['source']['priorReportSha256']!=hashes[str(args.cohort_report)]:raise ValueError('cohort_snapshot_mismatch')
    original_models=digest(previous['models']);rows=deepcopy(previous['fullCandidates'])
    input_revision=digest(dict(player=previous['source']['player']['scoreSha256'],
        public=previous['source']['publicInputs'],cohort=previous['source']['localSnapshotRevision']))
    v1_artifact=json.loads(args.v1_report.read_text())
    assert v1_artifact['inputRevision']==input_revision and v1_artifact['rollSpeedIPS']==20
    assert v1_artifact['source']['pbReportSha256']==hashes[str(args.pb_report)]
    assert v1_artifact['source']['currentFingerprint']==previous['source']['currentFingerprint']
    assert set(v1_artifact['predictions'])=={r['canonicalChartId'] for r in rows}
    from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare
    for r in rows:
        r['prediction']=deepcopy(v1_artifact['predictions'][r['canonicalChartId']])
        assert r['prediction']['rollSpeedIPS']==20
        r.update(prepare(r,prior['selectedEvidence'].get(r['canonicalChartId']),datetime.now(timezone.utc)))
    v1={r['canonicalChartId']:core_output(r,input_revision) for r in rows}
    from scripts.recommendation_pilot.v2_replay_r18 import predict
    now=datetime.now(timezone.utc)
    v2,v2source,reference_ceilings=predict(rows,previous,args.v2_dataset,args.pb_report.parent/'inputs',out,input_revision,now)
    from taiko_bot.recommendation_pilot import scoring_r18
    for chart,p in v1.items():
        p.update(referenceScoreCeiling=reference_ceilings.get(chart),referenceRollSpeedIPS=scoring_r18.ROLL_SPEED_IPS)
    print(json.dumps(dict(stage='v2',available=sum(p['status']=='available' for p in v2.values())),ensure_ascii=False),flush=True)
    personal_pbs={r['canonicalChartId']:r['currentPB'] for r in rows}
    for chart in v2:
        personal_pbs.setdefault(chart,prior['latestIntelligence']['scoreIndex'].get(chart,{}).get('pb'))
    cross=compare_pool(personal_pbs,v1,v2,input_revision=input_revision)
    # Preserve independent V2-only candidates if present in the frozen authority.
    for c in cross['rows']:
        if c['canonicalChartId'] in v1:continue
        song,course=map(int,c['canonicalChartId'].split(':')[1::2]);entry=prior['authority'].get(f'{song}:{course}',{})
        if entry.get('policies',{}).get('cn_current_playable',{}).get('eligible') is not True:continue
        pb=prior['latestIntelligence']['scoreIndex'].get(c['canonicalChartId'],{}).get('pb')
        if type(pb) is not int or pb<=0:continue
        from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare
        row=dict(canonicalChartId=c['canonicalChartId'],song_id=song,level=course,star=entry['officialStar'],
            title=prior['titles'].get(str(song),c['canonicalChartId']),currentPB=pb,
            viewerUrl=f'https://viewer.sakura-bot.cn/songs/{song}?difficulty={course}',
            prediction=dict(status='unavailable',reasonCodes=['v1_output_missing'],evidence=None))
        rows.append(prepare(row,prior['selectedEvidence'].get(c['canonicalChartId']),datetime.now(timezone.utc)))
    config=json.loads((args.pb_report.parent/'inputs/songs/rating_structured_with_ids.json').read_text())
    features={(int(f['id']),int(f['level'])):f for f in config['songs'].values() if f.get('id') and f.get('level')}
    mapping=normalize_song_tja_mapping(json.loads(args.mapping.read_text()))
    analyze_charts.priority=sorted({r['canonicalChartId'] for model in previous['models'].values() for r in model})
    if args.rhythm_cache:
        cached=json.loads(args.rhythm_cache.read_text())
        if (cached['source']['inputRevision']!=input_revision or cached['source']['pbReportSha256']!=hashes[str(args.pb_report)]
                or cached['source']['tjaMappingSha256']!=hashes[str(args.mapping)]):raise ValueError('rhythm cache input mismatch')
        rhythm,sources,coverage=cached['rhythm'],cached['source']['tjaSources'],cached['coverage']['rhythm']
        coverage=dict(coverage,reusedVerifiedArtifactSha256=file_hash(args.rhythm_cache),newTjaExtractions=0)
        del cached
    else:
        rhythm,sources,coverage=analyze_charts(rows,features,prior['authority'],mapping,tja_root,budget=args.chart_budget)
    print(json.dumps(dict(stage='rhythm',coverage=coverage),ensure_ascii=False),flush=True)
    samples=sample_rows([dict(r,prediction=v1[r['canonicalChartId']]) for r in rows],rhythm,features);profile=build_profile(samples)
    v2_rows=[dict(r,prediction=v2[r['canonicalChartId']]) for r in rows if r['canonicalChartId'] in v2]
    v2_samples=sample_rows(v2_rows,rhythm,features)
    fusion=run_fusion(rows,cross['rows'],rhythm,samples,as_of=now,v2_samples=v2_samples)
    focus={chart:dict(row=next((r for r in rows if r['canonicalChartId']==chart),None),
        comparison=next((r for r in cross['rows'] if r['canonicalChartId']==chart),None),
        rhythm={k:v for k,v in rhythm.get(chart,{}).items() if k in ('status','reason','summary','sourceHash','groups')},decisions=fusion['decisions'].get(chart),ownerDecision=None,
        observed='Frozen owner PB; not a new attempt',inference='Rhythm-specific weakness remains Unknown unless independent matched evidence supports it') for chart in FOCUS}
    controls=[chart for chart,r in rhythm.items() if chart not in FOCUS and 'mixed_12_24' in r.get('groups',[])][:8]
    for chart in controls:
        focus[chart]=dict(row=next((r for r in rows if r['canonicalChartId']==chart),None),
            rhythm={k:v for k,v in rhythm[chart].items() if k in ('status','reason','summary','sourceHash','groups')},
            decisions=fusion['decisions'].get(chart),ownerDecision=None,role='additional real 12+24 control')
    holdout=[r for r in samples if usable(r) and split_family(r['familyId'])=='holdout']
    holdout_summary=dict(count=len(holdout),families=len({r['familyId'] for r in holdout}),
        meanAbsoluteResidual=sum(abs(r['actualPB']-r['predictedPB']) for r in holdout)/len(holdout) if holdout else None,
        meanNormalizedAbsoluteResidual=sum(abs(residual(r)) for r in holdout)/len(holdout) if holdout else None,
        rows=[dict(canonicalChartId=r['canonicalChartId'],familyId=r['familyId'],actualPB=r['actualPB'],predictedPB=r['predictedPB'],residual=r['actualPB']-r['predictedPB'],groups=r['rhythm']['groups']) for r in holdout],
        claimedGeneralizationImprovement=False)
    from taiko_bot.recommendation_pilot.v2_prediction_r18 import holdout_report
    v2_holdout=holdout_report(v2,rhythm)
    holdout_summary['limitation']='V1 leave-target-out residuals; other holdout-family labels were not removed from V1 training'
    comparison={}
    for model,items in previous['models'].items():
        baseline=[r['canonicalChartId'] for r in items]
        comparison[model]={}
        for kind,selected in fusion['models']['Full Model'].items():
            ids=[r['canonicalChartId'] for r in selected]
            comparison[model][kind]=dict(added=[c for c in ids if c not in baseline],removed=[c for c in baseline if c not in ids],
                retainedRankChanged=sum(c in baseline and baseline.index(c)!=i for i,c in enumerate(ids)))
    report=dict(schema='bot-r1.8-comparison/1',generatedAt=now.isoformat(),
        source=dict(inputRevision=input_revision,pbReportSha256=hashes[str(args.pb_report)],cohortReportSha256=hashes[str(args.cohort_report)],
            frozenModelsSha256=original_models,currentFingerprint=previous['source']['currentFingerprint'],
            publicSourceInputs=deepcopy(previous['source']['publicSourceInputs']),
            v1=dict(artifactSha256=file_hash(args.v1_report),**{k:v for k,v in v1_artifact.items() if k!='predictions'}),v2=v2source,tjaMappingSha256=hashes[str(args.mapping)],tjaSources=sources),
        scoringReference=dict(version=scoring_r18.VERSION,rollSpeedIPS=scoring_r18.ROLL_SPEED_IPS,
            implementationSha256=file_hash(Path(scoring_r18.__file__)),
            formula='max_combo * initial_points + effective_roll_hits(20 IPS) * 100',
            v1='Core V1 recomputed from the same frozen Publication at fixed 20 IPS; historical M0-M3 unchanged',
            v2='Predictions, local PB ratios, residual controls and targets use 20 IPS'),
        coverage=dict(crossValidation=cross['coverage'],rhythm=coverage),crossValidation=cross,
        rhythm=rhythm,personalRhythmProfile=profile,v2PersonalRhythmProfile=build_profile(v2_samples),independentHoldout=v2_holdout,v1LeaveChartOutResidual=holdout_summary,
        fusion=fusion,baselineModels=previous['models'],baselineComparison=comparison,ownerReview=focus,
        validation=dict(codeValidation='Pending',realSongOwnerReview='Pending',ownerDecision=None,
            v2Integration='Independent V2 implemented and compared',
            productionDefaultsChanged=False,cohortRebuilt=False,fullCatalogScan=False),
        limitations=['R1.7.4 is absorbed here; no separate implementation or acceptance assumed.',
            'V2 implementation authorized by Owner; fixed experimental local-PB policy, no new Rating formula.',
            'V2 stable is a conservative cross-chart PB proxy, not observed repeat-play stability.',
            'All R1.8 V1/V2 predictions and ceilings use 20 IPS; M0-M3 remain historical outputs.',
            'V2 has strict train-family holdout; V1 is leave-target-out only. No fair split-matched improvement claim.',
            'Frozen PB observations are not future attempts; holdout tests chart residual association only.',
            'Confidence policies and 1% agreement tolerance are experimental; no personal probabilities.',
            'Cohort quantiles are references, not player limits. No quantile supplies a target score.',
            'Rhythm coverage is explicitly bounded; unanalyzed charts and insufficient personal groups remain Unknown.',
            'Owner decisions remain blank until supplied; historical M0–M3 and original workbook are preserved.'])
    report['source']['publicSourceInputs']['constants_id_v2.csv']={'sha256':v2source['datasetSha256']}
    for p,h in hashes.items():
        if file_hash(Path(p))!=h:raise ValueError('input advanced during replay')
    for chart,entry in sources.items():
        if file_hash(tja_root/entry['relativePath'])!=entry['sha256']:raise ValueError('selected TJA advanced')
    assert digest(previous['models'])==original_models
    path=out/'comparison.json';path.write_text(json.dumps(report,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
    from scripts.recommendation_pilot.render_r18 import write_review
    write_review(report,out)
    print(json.dumps(dict(stage='complete',coverage=report['coverage'],confidence=fusion['audit']['Full Model']['confidence'],
        top20={k:len(v) for k,v in fusion['models']['Full Model'].items()},profile={k:v['status'] for k,v in profile['groups'].items()},holdout=v2_holdout['count']),ensure_ascii=False))


if __name__=='__main__':main()
