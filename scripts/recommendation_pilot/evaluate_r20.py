"""One read-only real replay from an explicitly authorized Owner evidence chain."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT),str(ROOT/'packages/taiko-application/src'),str(ROOT/'tests/recommendation_pilot')]


def main():
    parser = argparse.ArgumentParser()
    for name in ('center','core-inputs','baseline','prepared','predictions','r173','r172','owner-receipt','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--owner-regression',action='store_true',
                        help='verify the four named regressions on the original Owner Publication')
    args = parser.parse_args()
    out = args.output.resolve()
    if any(out.is_relative_to(path.resolve()) for path in (ROOT,args.center,args.core_inputs,
                                                           args.baseline.parent,args.prepared.parent)):
        raise ValueError('new external private output required')
    os.umask(0o077)
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard, file_hash
    from scripts.recommendation_pilot.real_owner_review import bootstrap, capture, digest
    bootstrap(args.core_inputs,out)
    install_readonly_guard(out)
    from scripts.recommendation_pilot.portfolio_inputs import load, prepare, check, check_file
    from taiko_bot.portfolio import pb, flag, specialist, crown, bot
    from taiko_bot.portfolio.acceptance import metrics, review_rows
    from taiko_bot.portfolio.composer import compose, action_cards
    from taiko_bot.portfolio.contracts import plain
    from test_portfolio_pb import check_owner_replay
    import json
    def save(name, value):
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    manifest = dict(line.strip().split(maxsplit=1)[::-1] for line in
                    (args.baseline.parent/'SHA256SUMS').read_text().splitlines())
    check_file(args.baseline, manifest[args.baseline.name])
    baseline = load(args.baseline)
    receipt = load(args.owner_receipt)
    check(receipt['candidateCommit']=='2af89631fcecc7634bb357ed8c06c27da3056117','unknown Owner receipt')
    snapshot, store, meta, sources = prepare(args, baseline, datetime.now(timezone.utc))
    # The PB regression oracle observes the very same generation used by the composer.
    oracle = {}
    def checked_pb(snapshot):
        result = pb.generate(snapshot)
        if args.owner_regression:
            oracle.update(check_owner_replay(snapshot,result,baseline))
        return result
    portfolio = compose(snapshot,(SimpleNamespace(generate=checked_pb),flag,specialist,crown))
    diag = plain(portfolio.diagnostics)
    cards = action_cards(portfolio)
    bundle = dict(schema=bot.SCHEMA, principal=meta['playerId'], publication=snapshot.publication,
                  publication_view=digest(meta['publication']), fingerprint=snapshot.fingerprint,
                  catalog_revision=snapshot.catalog_revision, cards=cards)
    check(bot.valid_evidence(cards, datetime.fromisoformat(snapshot.as_of)), 'stale visible B4 evidence')
    documents = {}
    page_checks = 0
    from math import ceil
    for module in (None,*bot.LABELS):
        cmd = '推荐歌曲'+(' '+bot.LABELS[module] if module else '')
        filtered = [dict(c,goals=[g for g in c['goals'] if not module or g['module']==module]) for c in cards]
        filtered = [c for c in filtered if c['goals']]
        if module:
            filtered.sort(key=lambda c: c['goals'][0]['rank'])
        for index in range(max(1,ceil(len(filtered)/5))):
            page = filtered[index*5:index*5+5]
            evaluated = bot.page_priority(page)
            for m in bot.LABELS:
                ready = [r for (name,_),r in evaluated.items() if name==m]
                check(2*ready.count('ready_now')>=len(ready),'individual page B4 failure')
                page_checks += bool(ready)
            documents[cmd+' 第'+str(index+1)+'页']=bot.render(bundle,module,index+1)
    current, final_meta = capture(store)
    check(final_meta==meta and digest(current)==snapshot.fingerprint,'Publication advanced during replay')
    check(bot.catalog_stamp(args.center/'songs')==snapshot.catalog_revision,'catalog advanced during replay')
    previous = [r['canonicalChartId'] for r in baseline['models']['stable'][:10]]
    selected = [a.chart_id for a in portfolio.actions if a.module=='pb']
    compare_pb = dict(previous=previous,current=selected,overlap=len(set(previous)&set(selected)),
                      changedSelectedTargets=0,regressions=oracle)
    charts = {c.chart_id: dict(title=c.title, course=c.course, stars=c.stars) for c in snapshot.charts}
    for ranked in sources.pop('legacy').values():
        for row in ranked:
            cid = f"song:{row['song_id']}:course:{row['level']}"
            charts.setdefault(cid,dict(title=row['title'],course=row['level'],stars=None))
    acceptance = metrics(review_rows(bundle))
    check(all(v['reviewed']==0 for v in acceptance['groups'].values()),'historical verdict reused')
    pairs = [(g['chart_id'],g['kind']) for c in cards for g in c['goals']]
    check(len(set(pairs))==len(pairs),'duplicated action pair')
    for c in cards:
        for goal in c['goals']:
            if goal['module']=='flag':
                check(goal['target'] and goal['lifecycle']['field']=='best_score_rank','unbound FLAG')
    save('portfolio.json',bundle)
    save('technical.json',dict(replayAsOf=snapshot.as_of,sources=sources,charts=charts,
         diagnostics=diag,comparisonPB=compare_pb,receipt=receipt,
         receiptHash=file_hash(args.owner_receipt),baselineHash=manifest[args.baseline.name],
         accuracy=acceptance,scoringIPS=20,snapshotReverified=True,pageB4Checks=page_checks))
    save('bot-pages.json',documents)
    print(json.dumps(dict(modules={m:{k:v for k,v in stats.items() if k not in ('module_details',)}
                                  for m,stats in diag['modules'].items()},
         cards=len(cards),multiGoalCards=len(diag['shared_cards']),publicationSequence=meta['publication']['sequence'],
         ownerReviewed=0,pageB4Checks=page_checks,PBRegression=oracle),ensure_ascii=False))


if __name__=='__main__':
    main()
