"""Refresh a private R2.1 replay catalog from the center's current public datasets."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))

from scripts.recommendation_pilot.evaluate_r172 import file_hash, install_readonly_guard
from taiko_bot.portfolio.acceptance import digest, review_rows
from taiko_bot.portfolio.bot import catalog_stamp, PUBLIC_FILES
from taiko_bot.portfolio.catalog_structure import algorithm_revision, build, read_index, OFFICIAL
from taiko_bot.portfolio.cn_shelf import offered_stars


def read(path):
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


def write(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def levels(songs):
    return offered_stars(read(songs/'song_data.json'), read(songs/'song_data_raw.json'))


def same_structure(old, new):
    return old and new and new.get('sourceHash') and all(
        old.get(k) == new.get(k) for k in ('sourceHash', 'course', 'stars', 'notes'))


def chart_list(stars, songs):
    metas = {int(row['id']):row for row in read(songs/'song_data.json')}
    for cid, value in stars.items():
        _, song, _, course = cid.split(':')
        song, course = int(song), int(course)
        meta = metas[song]
        note_counts = meta.get('max_combo') or []
        notes = note_counts[course-1] if course <= len(note_counts) else None
        yield dict(id=cid, song=song, course=course, title=meta.get('song_name') or cid,
                   stars=value, notes=int(notes) if str(notes).isdecimal() else None,
                   path=meta.get('tja_path') or '')


def compare_and_build(args, stage, sources, revision):
    prior, old = read_index(args.previous)
    old_stars = levels(args.previous_songs)
    require(prior['catalogRevision'] == catalog_stamp(args.previous_songs)
            and prior['official']['source'] == OFFICIAL and prior['official']['complete'] is True
            and prior['algorithm'] == algorithm_revision()
            and old_stars == {k:v['stars'] for k,v in old.items()},
            'previous catalog is not the bound official reference')
    before = {k:{field:v.get(field) for field in ('sourceHash','course','stars','notes')} for k,v in old.items()}
    del old
    stars = levels(stage/'songs')
    added = sorted(stars.keys() - old_stars.keys())
    removed = sorted(old_stars.keys() - stars.keys())
    changed = sorted(k for k in stars.keys() & old_stars.keys() if stars[k] != old_stars[k])
    official = dict(prior['official'], currentLocalProjection=dict(
        rawSHA256=sources['song_data_raw.json'], mergedSHA256=sources['song_data.json'],
        previousCatalogRevision=prior['catalogRevision'], added=added, removed=removed, changedStars=changed))
    stats = build(chart_list(stars,stage/'songs'),args.tja_root,stage/'structure.jsonl.gz',revision,
                  official,previous=args.previous,asset_root=args.asset_root)
    new_header, new = read_index(stage/'structure.jsonl.gz')
    require(new_header['catalogRevision'] == revision and {k:v['stars'] for k,v in new.items()} == stars,
            'refreshed index is not bound to the current shelf')
    missing_sources = sum(not bool(row.get('sourceHash')) for row in new.values())
    require(not missing_sources, 'one or more playable local TJA resources could not be verified')
    reusable = {k for k in new if same_structure(before.get(k), new[k])}
    require(len(reusable) == stats['reused'], 'structure reuse count differs from source verification')
    summary = dict(officialAnchor=prior['official'], previousCatalogRevision=prior['catalogRevision'],
                   currentCatalogRevision=revision, datasetSHA256=sources, addedCharts=added,
                   removedCharts=removed, changedStars=changed, structure=stats,
                   structureSHA256=file_hash(stage/'structure.jsonl.gz'))
    return before, reusable, summary


def player_inputs(args, stage, before, reusable, summary):
    path = args.previous_state/'inputs'/('player-'+digest(args.player)+'.json')
    descriptor = read(path)
    require(descriptor['playerId'] == args.player, 'different player inputs')
    previous_catalog = read(args.previous_state/'inputs'/'catalog.json')
    require(Path(previous_catalog['structureIndex']).resolve() == args.previous.resolve(), 'old index binding differs')
    rhythm = read(Path(previous_catalog['rhythm']))
    require(rhythm['catalogRevision'] == summary['previousCatalogRevision'], 'rhythm not bound to old catalog')
    filtered = {k:v for k,v in rhythm['charts'].items() if k in reusable and v.get('sourceHash') == before[k]['sourceHash']}
    inputs = stage/'state'/'inputs'
    inputs.mkdir(parents=True)
    final_inputs = args.output.resolve()/'state'/'inputs'
    write(inputs/'rhythm.json', dict(catalogRevision=summary['currentCatalogRevision'], charts=filtered))
    write(inputs/'catalog.json', dict(structureIndex=str(args.output.resolve()/'structure.jsonl.gz'),
                                      rhythm=str(final_inputs/'rhythm.json')))
    cohort = read(Path(descriptor['cohort']))
    require(cohort['playerId'] == args.player and cohort['ownerExcluded'] is True, 'invalid private cohort')
    compatible = {k:v for k,v in cohort['charts'].items() if k in reusable}
    write(inputs/'cohort.json', dict(cohort, charts=compatible))
    archive_path = Path(descriptor['acceptedPortfolio'])
    verified_sha = descriptor.get('acceptedPortfolioSHA256')
    if args.accepted_receipt:
        receipt = read(args.accepted_receipt)
        archive = read(archive_path)
        expected = receipt['scope']['portfolioSHA256']
        require(verified_sha in (None, expected) and archive['principal'] == args.player and
                len(receipt['verdicts']) == 32 and set(receipt['verdicts'].values()) == {'ACCEPT'} and
                set(receipt['verdicts']) == {row['id'] for row in review_rows(archive)},
                'different Owner verdicts or archive')
        verified_sha = expected
    require(verified_sha and file_hash(archive_path) == verified_sha,
            'verified Owner portfolio checksum or accepted receipt required')
    write(inputs/path.name, dict(playerId=args.player, reviewedFamilies=descriptor['reviewedFamilies'],
          history=descriptor['history'], cohort=str(final_inputs/'cohort.json'),
          acceptedPortfolio=str(archive_path), acceptedPortfolioSHA256=verified_sha))
    summary.update(rhythmReused=len(filtered), cohortCharts=len(compatible), cohortRevision=cohort['revision'],
                   historicalCharts=len(descriptor['history']), reviewedFamilies=len(descriptor['reviewedFamilies']))
    # Captures the exact player metadata inputs without copying raw score records.
    summary['sourceHashes'] = {name:file_hash(src) for name,src in
        [('playerDescriptor',path),('previousIndex',args.previous),('previousCohort',Path(descriptor['cohort'])),
         ('previousRhythm',Path(previous_catalog['rhythm']))]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('songs','previous','previous-songs','previous-state','tja-root','asset-root','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--player',required=True)
    parser.add_argument('--accepted-receipt', type=Path, help='bind an older descriptor to the original Owner receipt')
    args = parser.parse_args()
    require(os.environ.get('QA_RUN_ID'), 'use the installed memory QA wrapper')
    os.umask(0o077)
    output = args.output.resolve()
    require(not output.exists() and not any(output.is_relative_to(p.resolve()) for p in (
            ROOT,args.songs.parent,args.tja_root,args.asset_root,args.previous.parent,args.previous_songs.parent,
            args.previous_state)), 'use a new private directory outside the source and input trees')
    output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/'bundle'
        # The stage and final paths share one private parent and a single atomic rename.
        install_readonly_guard(output.parent)
        (stage/'songs').mkdir(parents=True)
        names = (*PUBLIC_FILES, 'song_score.json', 'taiko_goku_all_levels_stream.json')
        sources = {n:file_hash(args.songs/n) for n in names}
        for name,value in sources.items():
            dest=stage/'songs'/name
            shutil.copyfile(args.songs/name,dest)
            require(file_hash(dest) == value, 'public catalog changed during capture')
        revision = catalog_stamp(stage/'songs')
        before, reusable, summary = compare_and_build(args, stage, sources, revision)
        player_inputs(args, stage, before, reusable, summary)
        require(all(file_hash(args.songs/n) == value for n,value in sources.items()),
                'public catalog advanced during verification')
        write(stage/'catalog-check.json',dict(summary, qa=os.environ['QA_RUN_ID']))
        stage.rename(output)
    print(json.dumps({k:summary[k] for k in ('currentCatalogRevision','structure','cohortCharts','rhythmReused',
                                             'historicalCharts','reviewedFamilies')},ensure_ascii=False))


if __name__ == '__main__':
    main()
