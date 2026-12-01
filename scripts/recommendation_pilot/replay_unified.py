"""Private, read-only R2.1 replay for an accepted native score Publication."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT/'packages/taiko-application/src')]


def read(path):
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


def write(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def prepare(args, current, meta):
    from scripts.recommendation_pilot.evaluate_r172 import file_hash
    from taiko_bot.portfolio.acceptance import digest, review_rows
    from taiko_bot.portfolio.bot import catalog_stamp
    from taiko_bot.portfolio.catalog_structure import algorithm_revision, read_index
    from sakura_taiko_core.rating.v1 import aggregate_topN_value
    from taiko_bot.runtime.player.center.recommendation_support.score_calculator import compute_all_from_userdata_records
    index_header, index = read_index(args.index)
    del index
    archive, receipt, seed = map(read, (args.owner, args.receipt, args.seed))
    check(file_hash(args.owner) == receipt['scope']['portfolioSHA256'] and
          set(receipt['verdicts'].values()) == {'ACCEPT'} and len(receipt['verdicts']) == 32 and
          set(receipt['verdicts']) == {row['id'] for row in review_rows(archive)}, 'incorrect accepted actions')
    scope = (args.player, meta['publication']['commitId'], digest(current), catalog_stamp(args.songs))
    for bundle in (archive, seed):
        check(tuple(bundle[k] for k in ('principal', 'publication', 'fingerprint', 'catalog_revision')) == scope
              and bundle['publication_view'] == digest(meta['publication']), 'unbound source material')
    check(index_header['catalogRevision'] == scope[-1] and index_header['algorithm'] == algorithm_revision()
          and index_header['official']['complete'], 'structure index revision mismatch')
    baseline, prior, latest = map(read, (args.baseline, args.r173, args.intelligence))
    manifest = dict(line.split(maxsplit=1)[::-1] for line in
                    (args.baseline.parent/'SHA256SUMS').read_text().splitlines())
    check(file_hash(args.baseline) == manifest[args.baseline.name], 'score evidence revision mismatch')
    check(prior['source']['player']['playerId'] == args.player and
          prior['source']['currentFingerprint'] == latest['fingerprint'] == scope[2],
          'different rating owner or snapshot')
    cohort = read(args.local_cohort)
    revision = cohort['snapshotRevision']
    check(revision == prior['source']['localSnapshotRevision'] == seed['cohort_revision'],
          'different cohort revision')
    charts = {}
    for row in baseline['rows']:
        evidence = row.get('cohort') or {}
        if evidence.get('source') is None:
            continue
        cid = row['canonicalChartId']
        source = cohort['charts'][cid]
        check(evidence['source'] == 'local-userdata' and not evidence['sourcesMerged']
              and source['ownerExcluded'] is True and source['ratingCenter'] == latest['rating'],
              'unbound cohort evidence')
        charts[cid] = evidence
    del cohort
    prepared = read(args.prepared)
    check(file_hash(args.prepared) == baseline['source']['inputSHA256'] and
          file_hash(args.predictions) == baseline['source']['hashes'][str(args.predictions)], 'unbound predictions')
    rhythm = prepared['rhythm']
    for cid, structure in rhythm.items():
        structure['maxBPM'] = prepared['maxBPM'].get(cid)
    del prepared, baseline
    reviewed = set(read(args.predictions)['protocol']['reviewedFamilies'])
    for row in seed['candidatePool']:
        if any(c['chart_id'] == row['chart_id'] for c in archive['cards']):
            reviewed.add(row['family'])
    history = read(args.specialist)['historical']
    for cid, items in read(args.precision)['historical'].items():
        existing = {e['id'] for e in history.get(cid, ())}
        history.setdefault(cid, []).extend(e for e in items if e['id'] not in existing)
    inputs = args.state/'inputs'
    check(not inputs.exists(), 'inputs already present')
    with tempfile.TemporaryDirectory(dir=args.state) as tmp:
        stage = Path(tmp)/'inputs'
        stage.mkdir(mode=0o700)
        write(stage/'seed.json', seed)
        write(stage/'cohort.json', dict(playerId=args.player, ownerExcluded=True, revision=revision,
                                       ratingCenter=latest['rating'], charts=charts))
        ratings = compute_all_from_userdata_records(current['songs'], args.songs/'rating_structured_with_ids.json')
        check(abs(aggregate_topN_value(ratings, 'AI_rating', 20) - latest['rating']) <= 1e-6,
              'score seed and current player rating do not match')
        write(stage/'rhythm.json', dict(catalogRevision=scope[-1], charts=rhythm))
        write(stage/'catalog.json', dict(structureIndex=str(args.index), rhythm=str(inputs/'rhythm.json')))
        write(stage/('player-'+digest(args.player)+'.json'), dict(playerId=args.player,
              acceptedPortfolio=str(args.owner), acceptedPortfolioSHA256=receipt['scope']['portfolioSHA256'],
              cohort=str(inputs/'cohort.json'), scoreSeed=str(inputs/'seed.json'),
              reviewedFamilies=sorted(reviewed), history=history))
        stage.rename(inputs)
    print(json.dumps(dict(prepared=True, publicationSequence=meta['publication']['sequence'],
                          cohortRevision=revision, cohortCharts=len(charts), scoreActions=len(seed['candidatePool']),
                          historicalCharts=len(history), reviewedFamilies=len(reviewed)), ensure_ascii=False))


def replay(args, current, meta, verify):
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.presentation import PAGE_SIZE, render, visible_actions
    from taiko_bot.portfolio.service import query
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.batch_selection import readiness
    from taiko_bot.portfolio.inputs import accepted_portfolio, player_inputs
    descriptor = player_inputs(args.state, args.player)
    accepted = accepted_portfolio(descriptor)
    def request(operation='query'):
        return query(args.state, args.player, meta['publication'], current, args.songs,
                     meta['fileTimes']['mtime'], operation=operation, verify=verify)
    def pages(batch):
        actions = batch['activeActions']
        cards = len({a['chart_id'] for a in actions})
        preview, delivered = [], []
        for page in range(1, max(1, (cards + PAGE_SIZE-1)//PAGE_SIZE) + 1):
            preview.append(render(batch, page))
            ids = visible_actions(batch, page)
            delivered.extend(ids)
            BatchStore(args.state, args.player).deliver(batch['batchId'], ids)
        check(len(delivered) == len(actions) and set(delivered) == {a['actionId'] for a in actions},
              'page exposure coverage mismatch')
        bands = Counter(a['evidence']['details']['flagChallengeFit']['band'] for a in actions if a['module']=='flag')
        b4 = {m: dict(Counter(readiness(a) for a in actions if a['module']==m and readiness(a)))
              for m in ('pb', 'flag', 'specialist', 'crown')}
        for row in b4.values():
            check(2*row.get('ready_now', 0) >= sum(row.values()), 'insufficient ready-now coverage')
        return preview, dict(actions=len(actions), cards=cards, modules=Counter(a['module'] for a in actions),
                             shortfalls=batch['shortfalls'], bands=bands, b4=b4)
    first = request()
    first_pages, first_stats = pages(first)
    same = request()
    check(same['batchId'] == first['batchId'] and same['activeActions'] == first['activeActions'], 'query drift')
    rotated = request('rotate')
    rotate_pages, rotate_stats = pages(rotated)
    check(first['batchId'] == rotated['batchId'] and first['candidatePool'] == rotated['candidatePool'],
          'rotation changed frozen pool')
    check(not {a['chart_id'] for a in first['activeActions']} & {a['chart_id'] for a in rotated['activeActions']},
          'rotation repeated an active chart')
    original = {a['actionId']:a for a in first['candidatePool']}
    check(all(a == original[a['actionId']] for a in rotated['activeActions']), 'rotated target changed')
    accepted_by_module = {module: [g for c in accepted['cards'] for g in c['goals'] if g['module']==module]
                          for module in ('pb','flag','specialist','crown')}
    def signature(action):
        return tuple(action[k] for k in ('chart_id','kind','target','challenge','goal'))
    retained = {m: len({signature(a) for a in first['activeActions'] if a['module']==m} &
                       {signature(a) for a in rows}) for m,rows in accepted_by_module.items()}
    for preview in first_pages + rotate_pages:
        check(not any(term in preview for term in ('Cohort','ESS','V1','V2','置信','残差','reason','evidence')),
              'internal evidence in public preview')
    verify()
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    write(args.output/'bot-pages.json', {'推荐歌曲': first_pages, '推荐歌曲 换一批':rotate_pages})
    (args.output/'Bot实际输出.md').write_text('\n\n'.join(
        f'## {cmd}\n\n' + '\n\n'.join(f"```text\n{text}\n```" for text in page_list)
        for cmd,page_list in [('推荐歌曲',first_pages),('推荐歌曲 换一批',rotate_pages)]), encoding='utf-8')
    result = dict(qa=os.environ['QA_RUN_ID'], player=args.player, snapshot=meta['publication'],
                  playerFingerprint=digest(current), catalogRevision=first['catalogRevision'],
                  cohortRevision=first['cohortRevision'], batchId=first['batchId'],
                  frozenPool=Counter(a['module'] for a in first['candidatePool']), initial=first_stats,
                  rotated=rotate_stats, retainedAcceptedActions=retained, ownerVerdict='PENDING')
    write(args.output/'回放摘要.json', result)
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare','replay'))
    for name in ('player','state','center','songs','output'):
        parser.add_argument('--'+name, type=str if name=='player' else Path, required=True)
    for name in ('index','seed','owner','receipt','r173','local-cohort','intelligence','baseline',
                 'prepared','predictions','specialist','precision'):
        parser.add_argument('--'+name, type=Path)
    args = parser.parse_args()
    check(os.environ.get('QA_RUN_ID'), 'run under the installed memory QA wrapper')
    os.umask(0o077)
    for path in (args.state,args.output):
        check(not any(path.resolve().is_relative_to(p.resolve()) for p in (args.center, args.songs, ROOT)),
              'private external output directory required')
    args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    from scripts.recommendation_pilot.real_owner_review import bootstrap, capture
    bootstrap(args.songs.parent,args.state)
    from taiko_store.publication import PublicationStore
    store = PublicationStore(args.center/'userdata', args.player)
    current, meta = capture(store)
    if args.stage == 'prepare':
        prepare(args, current, meta)
    else:
        def verify():
            check(capture(store)[1] == meta, 'player Publication advanced during replay')
        replay(args, current, meta, verify)


if __name__ == '__main__':
    main()
