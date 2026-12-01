"""Private round-three replay. Reuse the two reviewed rounds and the signed-off chart index."""
import argparse
from collections import defaultdict
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src')]


def checked_file(directory,name):
    from scripts.recommendation_pilot.portfolio_inputs import check_file
    hashes={filename.removeprefix('./'):h for h,filename in (line.split(maxsplit=1) for line in (directory/'SHA256SUMS').read_text().splitlines())}
    path=directory/name
    check_file(path,hashes[name])
    return path


def bind_reviews(archives,feedback,receipt):
    from taiko_bot.portfolio.review_versions import actions_by_key
    from scripts.recommendation_pilot.portfolio_inputs import check,check_file
    historical=defaultdict(list)
    for n,(directory,bundle) in enumerate(archives,1):
        block=receipt[f'round{n}']
        check_file(directory/'portfolio.json',block['source']['originalPortfolioSHA256'])
        check_file(checked_file(feedback,block['source']['filename']),block['source']['sha256'])
        actions=actions_by_key(bundle)
        check(len(actions)==len(block['actions']) and actions.keys()=={g['id'] for g in block['actions']},'receipt mismatch')
        for r in block['actions']:
            c,g=actions[r['id']]
            check((r['chart'],r['module'],r['goal'])==(c['chart_id'],g['module'],g['goal']),'review identity changed')
            if g['module']=='specialist':
                historical[c['chart_id']].append(dict(r,kind=g['kind'],round=n))
    return historical


def compose_reviewed(snapshot,archive,latest, *, specialist_plugin=None, round_number=3, vacant_ranks=None):
    from taiko_bot.portfolio import specialist_v2
    from taiko_bot.portfolio.composer import action_cards,compose
    from taiko_bot.portfolio.phase2_composer import FrozenModule,frozen_payload
    from taiko_bot.portfolio.review_versions import actions_by_key,content,version_for
    from taiko_bot.portfolio.acceptance import digest,metrics,review_rows
    from scripts.recommendation_pilot.portfolio_inputs import check
    frozen=('pb','flag','crown')
    plugins=[(specialist_plugin or specialist_v2) if m=='specialist' else FrozenModule(m,archive) for m in ('pb','flag','specialist','crown')]
    result=compose(snapshot,plugins)
    bundle={k:v for k,v in archive.items() if k not in ('cards','reviewVersions','reviewRound')}
    bundle.update(cards=action_cards(result),reviewRound=round_number)
    if vacant_ranks:
        for card in bundle['cards']:
            for goal in card['goals']:
                if goal['module']=='specialist':
                    goal['rank']=vacant_ranks[card['chart_id']]
    for m in frozen:
        check(frozen_payload(bundle,m)==frozen_payload(archive,m),'frozen module changed: '+m)
    previous={(c['chart_id'],g['module']):(key,c,g) for key,(c,g) in actions_by_key(archive).items()}
    versions={}
    verdicts={}
    for key,(c,g) in actions_by_key(bundle).items():
        old=previous.get((c['chart_id'],g['module']))
        unchanged=old and content(c,g)==content(*old[1:])
        if unchanged:
            revision=old[0]
            status=latest[revision]
            origin='inherited'
        else:
            revision=version_for(key,c,g)
            status,origin='PENDING',f'round{round_number}'
        check(g['module'] not in frozen or (unchanged and status=='ACCEPT'),'missing frozen Owner decision')
        versions[key]=dict(id=revision,source=origin,content=digest(content(c,g)),initialStatus=status,previous=old[0] if old else None)
        verdicts[revision]=status
    bundle['reviewVersions']=versions
    return bundle,metrics(review_rows(bundle),verdicts),result


def main():
    parser=argparse.ArgumentParser()
    for arg in ('center','round1','round2','feedback','sequences','output'):
        parser.add_argument('--'+arg,type=Path,required=True)
    args=parser.parse_args()
    out=args.output.resolve()
    if any(out.is_relative_to(p.resolve()) for p in (ROOT,args.center,args.round1,args.round2,args.feedback)):
        raise ValueError('use a new private directory')
    os.umask(0o077)
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.real_owner_review import bootstrap,capture,digest
    bootstrap(args.center,out)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard
    install_readonly_guard(out)
    from scripts.recommendation_pilot.portfolio_inputs import check,check_file,load,recent_changes
    from scripts.recommendation_pilot.snapshot_r17 import _index,_integer
    from scripts.recommendation_pilot.evaluate_phase2 import previews
    from taiko_store.publication import PublicationStore
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    from taiko_bot.portfolio import specialist_v2
    from taiko_bot.portfolio.bot import catalog_stamp,valid_evidence
    from taiko_bot.portfolio.contracts import ChartContext,PlayerSnapshot,plain
    from taiko_bot.portfolio.specialist_p2_profile import _v2_profile
    from taiko_bot.portfolio.specialist_burst import load_bursts
    archives=[(d,load(checked_file(d,'portfolio.json'))) for d in (args.round1,args.round2)]
    archive=archives[-1][1]
    check(all(archives[0][1][k]==archive[k] for k in ('principal','publication','catalog_revision','fingerprint')),'different prior inputs')
    receipt=load(checked_file(args.feedback,'逐项审核回执.json'))
    history=bind_reviews(archives,args.feedback,receipt)
    tech=load(checked_file(args.round2,'technical.json'))
    stimuli=load(checked_file(args.round2,'training-stimuli.json'))
    check_file(args.sequences,tech['boundSources'][str(args.sequences)])
    store=PublicationStore(args.center/'userdata',archive['principal'])
    current,meta=capture(store)
    songs=args.center/'songs'
    now=datetime.now(timezone.utc)
    check(digest(current)==archive['fingerprint'] and meta['publication']['commitId']==archive['publication']
          and digest(meta['publication'])==archive['publication_view'],'current Publication differs from reviewed source')
    check(catalog_stamp(songs)==archive['catalog_revision'],'catalog revision changed')
    records,_=_index(current)
    defaults,_=identity_inputs(songs/'song_data.json')
    charts=[]
    for cid,c in tech['charts'].items():
        song=int(cid.split(':')[1])
        rec=records.get(cid,{})
        charts.append(ChartContext(cid,str(defaults.get(song,song)),c['title'],c['course'],c['stars'],
            _integer(rec.get('high_score')),rec,{'rhythm':{'sourceHash':stimuli[cid]['source_hash']}}))
    recent={r['canonicalChartId'] for r in recent_changes(store,meta,current,now) if (r.get('pbDelta') or 0)>0}
    axes,obs,ranked,model=_v2_profile(current,songs/'constants_id_v2.csv',charts,defaults,recent)
    candidates=set(history).union(*(set(ids) for ids in ranked.values()))
    refs={cid:s['source_hash'] for cid,s in stimuli.items() if s['status']=='available' and cid in candidates}
    bursts=load_bursts(args.sequences,refs)
    specialist=specialist_v2.prepare(charts,axes,obs,ranked,stimuli,bursts,history)
    snapshot=PlayerSnapshot(archive['publication'],archive['fingerprint'],archive['catalog_revision'],
                            now.isoformat(),charts,{'specialist_v2':specialist})
    latest={r['id']:r['status'] for r in receipt['round2']['actions']}
    bundle,accuracy,result=compose_reviewed(snapshot,archive,latest)
    check(valid_evidence(bundle['cards'],now),'action evidence expired')
    end,end_meta=capture(store)
    check(meta==end_meta and digest(end)==snapshot.fingerprint and catalog_stamp(songs)==snapshot.catalog_revision,
          'inputs changed during replay')
    check_file(args.sequences,tech['boundSources'][str(args.sequences)])
    private=dict(publication=meta['publication']['sequence'],diagnosis=axes,model=model,selected=specialist['selected'],
                 weak=specialist['weak'],historical=history,evaluations=specialist['rows'],
                 diagnostics=plain(result.diagnostics),accuracy=accuracy)
    for name,value in [('portfolio.json',bundle),('specialist-review.json',private),('bot-pages.json',previews(bundle))]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    print(json.dumps({m:{k:r[k] for k in ('filled','quota','weak_charts','b4_status')}
                      for m,r in private['diagnostics']['modules'].items()}))


if __name__=='__main__':
    main()
