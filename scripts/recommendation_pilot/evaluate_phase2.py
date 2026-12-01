"""One private integrated replay. Frozen PB/FLAG lists are read directly from the archive."""
import argparse
from datetime import datetime, timezone
from math import ceil
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src')]


def previews(bundle):
    from taiko_bot.portfolio import bot
    result={}
    for module in (None,*bot.LABELS):
        count=sum(any(not module or g['module']==module for g in c['goals']) for c in bundle['cards'])
        name='推荐歌曲'+(' '+bot.LABELS[module] if module else '')
        for page in range(1,max(1,ceil(count/5))+1):
            result[f'{name} 第{page}页']=bot.render(bundle,module,page)
    return result


def main():
    parser=argparse.ArgumentParser()
    for arg in ('archive','receipt','center','r191','r172','predictions','sequences','prepared','output'):
        parser.add_argument('--'+arg,type=Path,required=True)
    parser.add_argument('--crown-observations',type=Path,
                        help='optional authorized verified attempt windows bound to the same Publication')
    args=parser.parse_args()
    out=args.output.resolve()
    if any(out.is_relative_to(p.resolve()) for p in (ROOT,args.center,args.archive,args.r191.parent)):
        raise ValueError('new external private delivery directory required')
    os.umask(0o077)
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import file_hash,install_readonly_guard
    from scripts.recommendation_pilot.real_owner_review import bootstrap,capture,digest
    bootstrap(args.center,out)
    install_readonly_guard(out)
    from scripts.recommendation_pilot.phase2_inputs import prepare
    from scripts.recommendation_pilot.portfolio_inputs import check_file,check,load
    from taiko_bot.portfolio import specialist_p2,achievement_p2,bot
    from taiko_bot.portfolio.review_versions import original_feedback,version_portfolio
    from taiko_bot.portfolio.phase2_composer import compose_phase2
    from taiko_bot.portfolio.contracts import plain
    def save(name,data):
        with (out/name).open('x') as stream:
            json.dump(data,stream,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            stream.write('\n')
    for folder,names in ((args.archive,('portfolio.json','BOT-R2.0-Owner.xlsx','technical.json')),
                         (args.r191.parent,(args.r191.name,))):
        manifest={line.split(maxsplit=1)[1]:line.split()[0] for line in (folder/'SHA256SUMS').read_text().splitlines()}
        for name in names:
            check_file(folder/name,manifest[name])
    archive=load(args.archive/'portfolio.json')
    attempt_hash=file_hash(args.crown_observations) if args.crown_observations else None
    receipt=load(args.receipt)
    feedback=original_feedback(archive,receipt)
    now=datetime.now(timezone.utc)
    snapshot,store,meta,stimuli,inputs=prepare(args,archive,feedback,now)
    bundle,portfolio=compose_phase2(snapshot,archive,specialist_p2,achievement_p2)
    review=version_portfolio(archive,bundle,receipt)
    check(bot.valid_evidence(bundle['cards'],now),'B4 evidence expired')
    diag=plain(portfolio.diagnostics)
    cards={c['chart_id']:c for c in bundle['cards']}
    original_shared=[c['chart_id'] for c in archive['cards'] if {'pb','flag'} <= {g['module'] for g in c['goals']}]
    check(all({'pb','flag'} <= {g['module'] for g in cards[k]['goals']} for k in original_shared),'lost frozen goals')
    pairs=[(g['chart_id'],g['kind']) for c in cards.values() for g in c['goals']]
    check(len(pairs)==len(set(pairs)),'duplicate chart and action')
    documents=previews(bundle)
    current,again=capture(store)
    check(again==meta and digest(current)==snapshot.fingerprint,'Publication advanced')
    check(snapshot.catalog_revision==bot.catalog_stamp(args.center/'songs'),'catalog advanced')
    check_file(args.sequences,load(args.r191)['source']['hashes'][str(args.sequences)])
    bound_sources={str(p):file_hash(p) for p in (args.receipt,args.archive/'portfolio.json',args.sequences)}
    if args.crown_observations:
        check_file(args.crown_observations,attempt_hash)
        bound_sources[str(args.crown_observations)]=attempt_hash
    save('portfolio.json',bundle)
    save('review-history.json',review)
    save('bot-pages.json',documents)
    save('technical.json',dict(inputs=inputs,asOf=snapshot.as_of,diagnostics=diag,
        charts={c.chart_id:dict(title=c.title,course=c.course,stars=c.stars) for c in snapshot.charts},
        boundSources=bound_sources,
        frozenSharedCards=original_shared))
    save('training-stimuli.json',{k:plain(v) for k,v in stimuli.items()})
    print(json.dumps(dict(publication=meta['publication']['sequence'],modules={m:v['filled'] for m,v in diag['modules'].items()},
        weak=diag['modules']['specialist']['weak_charts'],cards=len(cards),pages=len(documents),
        originalSharedCards=len(original_shared),groups=review['active']['groups'],newActions=review['round2']['newActions'])))


if __name__=='__main__':
    main()
