"""One isolated precision replay on explicitly identified, byte-bound catalog files."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src')]


def blocked_families(cards, defaults, duplicates, vacancy):
    parents={}
    def root(song):
        song=defaults.get(song,song)
        while song in parents:
            song=parents[song]
        return song
    for group in duplicates:
        ids=[int(cid.split(':')[1]) for cid in group]
        for other in ids[1:]:
            left,right=root(ids[0]),root(other)
            if left!=right:
                parents[right]=left
    occupied={root(int(c['chart_id'].split(':')[1])) for c in cards if
              any((c['chart_id'],g['kind'])!=vacancy for g in c['goals'])}
    return root,occupied


def run(args,out):
    from scripts.recommendation_pilot.evaluate_specialist_v2 import checked_file,compose_reviewed
    from scripts.recommendation_pilot.portfolio_owner import read_owner_workbook
    from scripts.recommendation_pilot.real_owner_review import capture,digest
    from scripts.recommendation_pilot.portfolio_inputs import check,check_file,load
    from scripts.recommendation_pilot.snapshot_r17 import _index,_integer
    from scripts.recommendation_pilot.evaluate_r172 import file_hash
    from scripts.recommendation_pilot.evaluate_phase2 import previews
    from taiko_store.publication import PublicationStore
    from taiko_bot.portfolio import precision_round4
    from taiko_bot.portfolio.bot import catalog_stamp,valid_evidence
    from taiko_bot.portfolio.review_versions import actions_by_key
    from taiko_bot.portfolio.contracts import ChartContext,PlayerSnapshot,plain
    from taiko_bot.portfolio.specialist_p2_profile import _v2_profile
    from taiko_bot.portfolio.precision_fit import measure_pool,evaluate,rank_key
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    p3=args.round3
    archive=load(checked_file(p3,'portfolio.json'))
    earlier=load(checked_file(p3,'specialist-review.json'))
    template=checked_file(p3,'BOT-R2.0-第三轮专项-Owner.xlsx')
    reviewed=read_owner_workbook(archive,args.reviewed,template=template)
    latest=reviewed['verdicts']
    receipt=load(args.receipt)
    check(receipt['verdicts']==latest and receipt['notes']==reviewed['notes'] and receipt['sourceSHA256']==file_hash(args.reviewed)
          and receipt['portfolioSHA256']==file_hash(p3/'portfolio.json'),'prior receipt mismatch')
    originals=actions_by_key(archive)
    rejected=[(key,c,g) for key,(c,g) in originals.items() if latest[key]!='ACCEPT']
    check(len(originals)==32 and len(rejected)==1,'expected 31 accepted actions and one rejected precision')
    old_id,old_card,old_goal=rejected[0]
    check(old_goal['module']=='specialist' and old_goal['kind']=='train_accuracy_power' and latest[old_id]=='REJECT','invalid vacancy')
    def anchor():
        payload,meta=capture(store)
        actual=dict(publication=meta['publication']['commitId'],publication_view=digest(meta['publication']),
                    fingerprint=digest(payload),catalog_revision=catalog_stamp(args.catalog))
        difference={k:dict(expected=archive[k],observed=v) for k,v in actual.items() if v!=archive[k]}
        if difference:
            (out/'input-difference.json').write_text(json.dumps(difference,indent=2))
            raise ValueError('replay stopped: frozen inputs differ')
        return payload
    store=PublicationStore(args.center/'userdata',archive['principal'])
    current=anchor()
    tech=load(checked_file(args.round2,'technical.json'))
    structures=load(checked_file(args.round2,'training-stimuli.json'))
    check(tech['inputs']['official']['complete'] and tech['inputs']['official']['source']=='https://wl-taiko.wahlap.net/api/user/all/songs',
          'incomplete official CN catalog authority')
    p2=load(checked_file(args.round2,'portfolio.json'))
    check(all(archive[k]==p2[k] for k in ('fingerprint','catalog_revision','publication','principal')),'input chain differs')
    sequence_hash=tech['boundSources'][str(args.sequences)]
    check_file(args.sequences,sequence_hash)
    identity=load(args.identities)
    check(identity['source']['sequencesSha256']==sequence_hash and identity['source']['currentFingerprint']==archive['fingerprint'],
          'duplicate identity evidence differs')
    defaults,_=identity_inputs(args.catalog/'song_data.json')
    family,occupied=blocked_families(archive['cards'],defaults,identity['duplicateGroups'],(old_card['chart_id'],old_goal['kind']))
    records,_=_index(current)
    charts={}
    for cid,c in tech['charts'].items():
        sid=int(cid.split(':')[1])
        check(cid==f"song:{sid}:course:{c['course']}",'chart identity mismatch')
        rec=records.get(cid,{})
        charts[cid]=ChartContext(cid,str(defaults.get(sid,sid)),c['title'],c['course'],c['stars'],_integer(rec.get('high_score')),
                                 rec,{'rhythm':{'sourceHash':structures[cid]['source_hash']}})
    profile,observed,pools,_=_v2_profile(current,args.catalog/'constants_id_v2.csv',list(charts.values()),defaults,set())
    axis='accuracy_power'
    original_profile=earlier['diagnosis'][axis]
    check(all(profile[axis][k]==original_profile[k] for k in ('coverage','capacity','relativeDeficit','top20','cutoff')),
          'third-round native accuracy baseline differs')
    pool=pools[axis]
    history=earlier['historical']
    history.setdefault(old_card['chart_id'],[]).append(dict(kind=old_goal['kind'],round=3,status='REJECT',id=old_id,
                    note=reviewed['notes'].get(old_id),title=old_card['title']))
    past={cid:[r for r in rows if r['kind']=='train_accuracy_power' and r['status']=='REJECT'] for cid,rows in history.items()}
    negatives={cid for cid,rows in past.items() if rows}
    audit_ids=set(pool)|negatives
    refs={cid:(structures[cid]['source_hash'],observed[cid]['totalNotes']) for cid in audit_ids if cid in observed
          and structures[cid]['status']=='available'}
    timelines,missing=measure_pool(args.sequences,refs)
    evaluations={}
    for cid in sorted(audit_ids):
        row=evaluate(charts[cid],original_profile,observed.get(cid),structures[cid],timelines.get(cid),past.get(cid,[]))
        extra=[]
        if cid not in pool:
            extra.append('未进入本版原生精度候选池')
        if family(int(cid.split(':')[1])) in occupied:
            extra.append('与已有入选动作属于同一歌曲族')
        if cid in missing:
            extra.append(missing[cid])
        row['reasons']+=extra
        row.update(eligible=not row['reasons'],chart=dict(id=cid,title=charts[cid].title,course=charts[cid].course,stars=charts[cid].stars))
        evaluations[cid]=row
    ranking=sorted(((cid,row) for cid,row in evaluations.items() if row['eligible']),key=rank_key)
    winner=ranking[0] if ranking else None
    now=datetime.now(timezone.utc)
    snapshot=PlayerSnapshot(archive['publication'],archive['fingerprint'],archive['catalog_revision'],now.isoformat(),
                            list(charts.values()),{'precision_round4':dict(archive=archive,winner=winner)})
    ranks={c['chart_id']:g['rank'] for key,(c,g) in originals.items() if g['module']=='specialist' and latest[key]=='ACCEPT'}
    bundle,accuracy,result=compose_reviewed(snapshot,archive,latest,specialist_plugin=precision_round4,round_number=4,
                                            vacant_ranks=None if winner else ranks)
    by_id=actions_by_key(bundle)
    check(set(originals)-{old_id}<=set(by_id) and old_id not in by_id,'accepted identity or rejected action mismatch')
    for key in originals.keys() & by_id.keys():
        c,g=originals[key]; new,goal=by_id[key]
        check(g==goal and all(c[k]==new[k] for k in ('chart_id','title','course','stars')),'frozen action payload changed')
    if winner:
        new_ids=set(by_id)-set(originals)
        check(len(new_ids)==1 and by_id[next(iter(new_ids))][1]['rank']==old_goal['rank'],'wrong replacement position')
        check(result.diagnostics['modules']['specialist']['weak_charts']>=3,'weak coverage lost')
    check(valid_evidence(bundle['cards'],now),'frozen evidence no longer valid')
    pages=previews(bundle)
    old_pages=load(checked_file(p3,'bot-pages.json'))
    check(all(pages[k]==v for k,v in old_pages.items() if k.startswith(('推荐歌曲 PB','推荐歌曲 FLAG','推荐歌曲 皇冠'))),
          'frozen module rendering changed')
    anchor()
    check_file(args.sequences,sequence_hash)
    for name,value in [('portfolio.json',bundle),('bot-pages.json',pages),('precision-analysis.json',dict(
            model='rating-v2-accuracy/round4',publication=earlier['publication'],catalogRevision=archive['catalog_revision'],
            catalogMode='verified-offline',profile=original_profile,pool=pool,ranked=[cid for cid,_ in ranking],
            evaluations=evaluations,historical={k:v for k,v in past.items() if v},priorVerdicts=latest,priorWorkbook=file_hash(args.reviewed),
            owner=accuracy,diagnostics=plain(result.diagnostics)))]:
        with (out/name).open('x') as f:
            json.dump(value,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    print(json.dumps(dict(pool=len(pool),withBoundTimeline=len(timelines),eligible=len(ranking),
                         selected=winner[1]['chart']['title'] if winner else None,frozen=31),ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for arg in ('center','catalog','round2','round3','reviewed','receipt','sequences','identities','output'):
        parser.add_argument('--'+arg,type=Path,required=True)
    args=parser.parse_args()
    out=args.output.resolve()
    if any(out.is_relative_to(p.resolve()) for p in (ROOT,args.center,args.catalog,args.round2,args.round3)):
        raise ValueError('separate private output directory required')
    os.umask(0o077)
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(args.center,out)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard
    install_readonly_guard(out)
    run(args,out)
