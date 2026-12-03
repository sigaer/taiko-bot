"""Re-run only Specialist from the full structure index on the accepted Publication."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src')]


def run(args):
    from scripts.recommendation_pilot.real_owner_review import capture,digest
    from scripts.recommendation_pilot.evaluate_r172 import file_hash
    from scripts.recommendation_pilot.evaluate_phase2 import previews
    from scripts.recommendation_pilot.evaluate_precision_r4 import blocked_families
    from scripts.recommendation_pilot.evaluate_specialist_v2 import checked_file,compose_reviewed
    from scripts.recommendation_pilot.portfolio_owner import read_owner_workbook
    from scripts.recommendation_pilot.portfolio_inputs import check,load
    from scripts.recommendation_pilot.snapshot_r17 import _index,_integer
    from taiko_store.publication import PublicationStore
    from taiko_bot.portfolio.bot import catalog_stamp
    from taiko_bot.portfolio.catalog_structure import read_index,algorithm_revision
    from taiko_bot.portfolio.contracts import ChartContext,PlayerSnapshot
    from taiko_bot.portfolio.full_specialist import evaluate_pool,select,SpecialistSelection
    from taiko_bot.portfolio.phase2_composer import FrozenModule,module_rows
    from taiko_bot.portfolio.specialist_complex import BREAKTHROUGH, CONSOLIDATION, preferred_mode
    from taiko_bot.portfolio.specialist_p2_profile import _v2_profile
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs

    portfolio_path=checked_file(args.round4,'portfolio.json')
    archive=load(portfolio_path)
    receipt=load(args.receipt)
    check(receipt['portfolioSHA256']==file_hash(portfolio_path) and
          receipt['sourceSHA256']==file_hash(args.reviewed),'incorrect Owner master')
    latest=read_owner_workbook(archive,args.reviewed)['verdicts']
    check(receipt['verdicts']==latest and len(latest)==32 and set(latest.values())=={'ACCEPT'},'expected accepted baseline')
    previous=load(checked_file(args.round3,'specialist-review.json'))
    audit4=load(checked_file(args.round4,'precision-analysis.json'))
    origin=load(checked_file(args.round2,'technical.json'))
    history=previous['historical']
    for cid,events in audit4['historical'].items():
        existing={e['id'] for e in history.get(cid,[])}
        history.setdefault(cid,[]).extend(e for e in events if e['id'] not in existing)
    store=PublicationStore(args.center/'userdata',archive['principal'])
    def anchor():
        payload,meta=capture(store)
        check(meta['publication']['commitId']==archive['publication'] and digest(meta['publication'])==archive['publication_view']
              and digest(payload)==archive['fingerprint'] and catalog_stamp(args.catalog)==archive['catalog_revision'],
              'frozen Publication or catalog mismatch')
        return payload
    current=anchor()
    header,index=read_index(args.index)
    check(header['official']==origin['inputs']['official'] and header['catalogRevision']==archive['catalog_revision']
          and header['algorithm']==algorithm_revision(),'catalog structure revision mismatch')
    # Positions stay in the reusable index. Ranking needs only scalar metrics and closing windows.
    for entry in index.values():
        entry.pop('routes',None)
        if 'timing' in entry:
            for field in ('allTimingTransitions','transitionPositions'):
                entry['timing'].pop(field)
    records,diagnostics=_index(current)
    ambiguous=set(diagnostics['ambiguousCharts'])
    defaults,_=identity_inputs(args.catalog/'song_data.json')
    identities=load(args.identities)
    check(identities['source']['currentFingerprint']==archive['fingerprint'] and
          identities['source']['sequencesSha256'] in origin['boundSources'].values(),'different chart identity evidence')
    family,_=blocked_families([],defaults,identities['duplicateGroups'],None)
    def contexts(merge):
        charts={}
        for cid,row in index.items():
            record=records.get(cid,{})
            sid=row['song']
            group=family(sid) if merge else defaults.get(sid,sid)
            charts[cid]=ChartContext(cid,str(group),row['title'],row['course'],row['stars'],_integer(record.get('high_score')),
                            record,{'rhythm':{'sourceHash':row.get('sourceHash')}})
        return charts
    axes,ratings,pools,_=_v2_profile(current,args.catalog/'constants_id_v2.csv',list(contexts(False).values()),defaults,set(),
                                    include_reached_complex=True)
    for axis,profile in axes.items():
        check(all(previous['diagnosis'][axis][key]==profile[key] for key in ('coverage','capacity','relativeDeficit','top20')),
              'old and new native player profiles differ')
    weak=sorted((d for d,v in axes.items() if v['coverage']>=20 and v['relativeDeficit']>=.01),
                key=lambda d:-axes[d]['relativeDeficit'])
    charts=contexts(True)
    rows,ranks,structural_retrieval=evaluate_pool(charts,index,ratings,pools,axes,history,ambiguous)
    snapshot=PlayerSnapshot(archive['publication'],archive['fingerprint'],archive['catalog_revision'],
                            datetime.now(timezone.utc).isoformat(),list(charts.values()),{})
    selected=select(ranks,weak,charts,axes)
    old_actions=FrozenModule('specialist',archive).generate(snapshot).candidates
    old={(g.chart_id,g.kind.removeprefix('train_')):g for g in old_actions}
    plug=SpecialistSelection(selected,rows,charts,weak,old)
    bundle,accuracy,_=compose_reviewed(snapshot,archive,latest,specialist_plugin=plug,round_number=8)
    check([(c['chart_id'],g['kind'].removeprefix('train_')) for c,g in module_rows(bundle,'specialist')]==selected,
          'composed specialty differs from evaluated selection')
    pages=previews(bundle)
    old_pages=load(checked_file(args.round4,'bot-pages.json'))
    check(all(pages[k]==v for k,v in old_pages.items() if k.startswith(('推荐歌曲 PB','推荐歌曲 FLAG','推荐歌曲 皇冠'))),
          'frozen Bot pages changed')
    counts={axis:dict(retrieved=len(pools[axis])+structural_retrieval.get(axis,0),nativeRetrieved=len(pools[axis]),
                            structurallyRated=sum(rows[c][axis].get('demandSource')=='similar' for c in ids),
                            admitted=len(ids),indirect=sum(rows[c][axis]['source']=='similar' for c in ids))
            for axis,ids in ranks.items()}
    from taiko_bot.portfolio.precision_fit import structure_issues
    from taiko_bot.portfolio.specialist_similar import references,judgements
    structural_only=sorted((cid for cid in pools['accuracy_power'] if 'timing' in index[cid] and
        not structure_issues(index[cid]['timing'])),key=lambda cid:(
        -index[cid]['timing']['whole']['stable'],-index[cid]['timing']['patternStability'],cid))
    observations={cid:judgements(charts[cid],r['totalNotes']) for cid,r in ratings.items() if
                  cid not in ambiguous and 'timing' in index[cid] and index[cid]['notes']==r['totalNotes'] and r['actual']}
    observations={cid:v for cid,v in observations.items() if v}
    # Each observed chart is held out of its own references, including duplicate families.
    # This checks transfer of judgement evidence, independently of Owner acceptance.
    holdout=Counter()
    for cid in structural_only:
        if cid not in observations:
            continue
        peers=references(cid,'accuracy_power',charts,index,ratings,observations)
        if len(peers['peers'])<3:
            holdout['insufficient']+=1
            continue
        c=observations[cid]
        real=c['ok']>=4 and c['ok']>=8*c['ng'] and c['ng']/index[cid]['notes']<=.005
        holdout['supported' if peers['eligible'] else 'unsupported']+=1
        holdout['correct']+=int(real==peers['eligible'])
        holdout['supportedAndObserved']+=int(real and peers['eligible'])
    accounting={cid:dict(title=e['title'],course=e['course'],stars=e['stars'],notes=e['notes'],structure=e.get('error','available'),
                         native=cid in ratings,recorded=bool(charts[cid].record),ambiguous=cid in ambiguous)
                for cid,e in index.items()}
    complex_tracks = {mode: [cid for cid in ranks['complex'] if rows[cid]['complex']['trainingMode']==mode]
                      for mode in (BREAKTHROUGH, CONSOLIDATION)}
    anchor()
    args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
    for name,value in [('portfolio',bundle),('bot-pages',pages),('comparison',dict(
            catalog=header['catalogRevision'],publication=previous['publication'],counts=counts,accuracy=accuracy,
            structural=Counter(r.get('error','available') for r in index.values()),structureOnlyPrecision=structural_only,
            similarHoldout=holdout,nativeCharts=len(ratings),
            complexTracks=complex_tracks,complexPreferredMode=preferred_mode(axes['complex']),
            chartCount=len(index),weak=weak,selected=selected,previous=list(old),byAxis=ranks,
            evaluations=rows,charts=accounting))]:
        with (args.output/(name+'.json')).open('x') as out:
            json.dump(value,out,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    print(json.dumps(dict(indexed=len(index),native=len(ratings),counts=counts,selected=selected),ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('center','catalog','round2','round3','round4','reviewed','receipt','index','identities','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    if any(args.output.resolve().is_relative_to(p.resolve()) for p in (ROOT,args.center,args.catalog,args.round2,args.round3,args.round4)):
        raise ValueError('use separate private output')
    os.umask(0o077)
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(args.center,args.output)
    run(args)
