"""Private, read-only compact-sheet replay for an accepted native score Publication."""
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


def historical_slates(source, batch_id, meta, fingerprint, songs):
    """Read exactly one frozen batch and the two action sets confirmed in its ledger."""
    from contextlib import closing
    import sqlite3
    from taiko_bot.portfolio.inputs import revision
    path = source.path.absolute().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(path, uri=True)) as db:
        db.execute('BEGIN')
        row = db.execute('SELECT snapshot, sequence, fingerprint, material FROM batches WHERE id=?',
                         (batch_id,)).fetchone()
        check(row and row[:3] == (meta['publication']['commitId'],meta['publication']['sequence'],fingerprint),
              'historical batch belongs to another Publication')
        material = json.loads(row[3])
        check(material['catalogRevision'] == revision(songs), 'frozen batch catalog differs')
        expected = [set(), set()]
        rotation = 0
        for kind, body in db.execute('SELECT type,body FROM events WHERE batch=? ORDER BY rowid', (batch_id,)):
            event = json.loads(body)
            check(event['playerId'] == source.player_id and event['batchId'] == batch_id, 'unbound event')
            if kind == 'RecommendationBatchRotated':
                rotation = event['payload']['rotation']
                check(rotation == 1, 'source contains more than one rotation')
            if kind == 'RecommendationDelivered':
                expected[rotation].add(event['actionId'])
    check(all(expected) and not expected[0] & expected[1], 'source lacks two distinct delivered batches')
    return material, expected


def image_result(batch, path, store, assets):
    from PIL import Image
    from hashlib import sha256
    from taiko_bot.portfolio.presentation import project_bot, render_image
    from taiko_bot.portfolio.batch_selection import readiness
    actions = batch['displayActions']
    sheet = project_bot(batch)
    check(sheet.action_ids == tuple(a['actionId'] for a in actions), 'sheet exposure coverage mismatch')
    check(len(actions) == len({a['family'] for a in actions}), 'duplicate song in display')
    titles = {section.module: [card.title for card in section.cards] for section in sheet.sections}
    for section in sheet.sections:
        for card in section.cards:
            check(not any(term in ' '.join(card.lines) for term in ('Cohort','ESS','V1','V2','置信','残差','evidence')),
                  'technical details in public goal text')
    png = render_image(sheet, assets=assets)
    with path.open('xb') as output:
        output.write(png)
    with Image.open(path) as image:
        check(image.format == 'PNG' and image.width > 0 and image.height > 0, 'invalid image')
        size = image.size
        image.load()
    # In offline QA the local transport acknowledges receipt after fully decoding the PNG.
    store.deliver(batch['batchId'], sheet.action_ids)
    bands = Counter(a['evidence']['details']['flagChallengeFit']['band'] for a in actions if a['module']=='flag')
    b4 = {m: dict(Counter(readiness(a) for a in actions if a['module']==m and readiness(a)))
          for m in ('pb', 'flag', 'specialist', 'crown')}
    for row in b4.values():
        check(2*row.get('ready_now', 0) >= sum(row.values()), 'insufficient ready-now coverage')
    return dict(actions=len(actions), cards=len({a['chart_id'] for a in actions}),
                modules=Counter(a['module'] for a in actions), titles=titles, bands=bands, b4=b4,
                flagStars=dict(Counter(a['stars'] for a in actions if a['module'] == 'flag')),
                image=dict(name=path.name, pixels=size, bytes=len(png), sha256=sha256(png).hexdigest(),
                           confirmedActions=len(sheet.action_ids)))


def replay(args, current, meta, verify):
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.service import query
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.inputs import accepted_portfolio, player_inputs, shelf
    check(not args.output.exists(), 'a new output directory is required')
    store = BatchStore(args.state, args.player)
    check(not store.exists(), 'a fresh player replay state is required')
    accepted = accepted_portfolio(player_inputs(args.frozen_state or args.state, args.player))
    fingerprint = digest(current)
    expected = None
    if args.frozen_state:
        check(args.frozen_batch, '--frozen-batch must bind the archived material')
        source = BatchStore(args.frozen_state, args.player)
        material, expected = historical_slates(source, args.frozen_batch, meta, fingerprint, args.songs)
        eligible = shelf(args.songs)
        def request(operation='query'):
            return store.query(meta['publication']['commitId'], fingerprint, current, lambda: material,
                               operation=operation, sequence=meta['publication']['sequence'],
                               eligible=eligible, verify=verify)
    else:
        def request(operation='query'):
            return query(args.state, args.player, meta['publication'], current, args.songs,
                         meta['fileTimes']['mtime'], operation=operation, verify=verify)
    args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        report = Path(tmp)/'report'
        report.mkdir(mode=0o700)
        assets = args.center / 'assets'
        first = request()
        first_stats = image_result(first, report/'首批.png', store, assets)
        from hashlib import sha256
        from taiko_bot.portfolio.presentation import project_bot, render_image
        def verify_repeat(batch, stats):
            same = request('refresh')
            check(same['batchId'] == batch['batchId'] and same['displayActions'] == batch['displayActions'],
                  'same snapshot changed selection or goals')
            sheet = project_bot(same)
            check(sha256(render_image(sheet, assets=assets)).hexdigest() == stats['image']['sha256'], 'same snapshot changed PNG')
            prior = store.events(batch['batchId'])
            store.deliver(batch['batchId'], sheet.action_ids)
            check(store.events(batch['batchId']) == prior, 'repeat delivery added events')

        verify_repeat(first, first_stats)
        rotated = request('rotate')
        rotate_stats = image_result(rotated, report/'换一批.png', store, assets)
        verify_repeat(rotated, rotate_stats)
        check(first['batchId'] == rotated['batchId'] and first['candidatePool'] == rotated['candidatePool']
              and first['activeActions'] == rotated['activeActions'], 'rotation changed frozen batch')
        views = (first['displayActions'], rotated['displayActions'])
        overlap = {a['family'] for a in views[0]} & {a['family'] for a in views[1]}
        original = {a['actionId']: a for a in first['candidatePool']}
        check(all(a == original[a['actionId']] for view in views for a in view), 'frozen goal changed')
        if expected is not None:
            check(expected[0] == {a['actionId'] for a in first['activeActions']}, 'historical full slate changed')
        deliveries = [e for e in store.events(first['batchId']) if e['eventType'] == 'RecommendationDelivered']
        shown = {a['actionId'] for view in views for a in view}
        check(len(deliveries) == len(shown) and {e['actionId'] for e in deliveries} == shown,
              'ledger coverage mismatch')
        def signature(action):
            return tuple(action[k] for k in ('chart_id','kind','target','challenge','goal'))
        retained = {m: len({signature(a) for a in first['activeActions'] if a['module']==m} &
                           {signature(a) for c in accepted['cards'] for a in c['goals'] if a['module']==m})
                    for m in ('pb','flag','specialist','crown')}
        verify()
        result = dict(qa=os.environ['QA_RUN_ID'], player=args.player, snapshot=meta['publication'],
                      playerFingerprint=fingerprint, catalogRevision=first['catalogRevision'],
                      cohortRevision=first['cohortRevision'], batchId=first['batchId'],
                      frozenQuota=Counter(a['module'] for a in first['activeActions']),
                      overlap=len(overlap), uniqueExposures=len(deliveries), repeatExposures=0,
                      prefixFlagStars=[a['stars'] for a in first['activeActions'] if a['module']=='flag'][:4],
                      frozenPool=Counter(a['module'] for a in first['candidatePool']), initial=first_stats,
                      rotated=rotate_stats, retainedAcceptedActions=retained, ownerVerdict='PENDING')
        if expected is not None:
            result.update(sourceBatchId=args.frozen_batch, historicalFullSlateMatches=len(expected[0]))
        write(report/'回放摘要.json', result)
        report.rename(args.output)
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare','replay'))
    for name in ('player','state','center','songs','output'):
        parser.add_argument('--'+name, type=str if name=='player' else Path, required=True)
    for name in ('index','seed','owner','receipt','r173','local-cohort','intelligence','baseline',
                 'prepared','predictions','specialist','precision'):
        parser.add_argument('--'+name, type=Path)
    parser.add_argument('--frozen-state', type=Path, help='read-only historical batch directory for image replay')
    parser.add_argument('--frozen-batch', help='historical batch ID from its QA receipt')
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
