"""Installed worker smoke check: current public catalog, synthetic scores, scratch DB."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--songs', type=Path, required=True)
    parser.add_argument('--assets', type=Path, required=True)
    args = parser.parse_args()
    scratch = Path(os.environ['QA_RUN_TMPDIR']) / 'synthetic-recommendation'
    (scratch / 'inputs').mkdir(parents=True)
    os.environ.update(TAIKO_CENTER_ROOT=str(args.songs.parent), TAIKO_COMPUTE_ONLY='1',
                      TAIKO_RUNTIME_ENV_FILE=str(scratch / 'absent.env'))
    from taiko_bot.portfolio.inputs import read, revision
    from taiko_bot.portfolio.service import query
    from taiko_bot.portfolio.presentation import project_bot, render_image
    from taiko_bot.portfolio.catalog_material import charts_for
    config = read(args.state / 'inputs/catalog.json')
    (scratch / 'inputs/catalog.json').write_text(json.dumps(config))
    cache = args.state / 'catalog-material.jsonl.gz'
    if cache.exists():
        shutil.copyfile(cache, scratch / cache.name)
    charts = charts_for(read(args.songs / 'song_data.json'), read(args.songs / 'song_data_raw.json'))
    records = [dict(song_no=c['song'], level=4, high_score=980000, stage_cnt=10,
                    clear_cnt=5, full_combo_cnt=0, dondaful_combo_cnt=0,
                    good_cnt=c['notes']-11, ok_cnt=10, ng_cnt=1, combo_cnt=c['notes']//2)
               for c in charts if c['course'] == 4 and c['stars'] == 8 and (c['notes'] or 0) > 11][:40]
    assert len(records) == 40
    current = dict(songs=records)
    publication = dict(commitId='synthetic-catalog-smoke', sequence=1)
    batch = query(scratch, 'synthetic-catalog-smoke', publication, current, args.songs,
                  datetime.now(timezone.utc).timestamp())
    assert batch['catalogRevision'] == revision(args.songs)
    assert batch['displayActions'], 'no recommendations generated'
    sheet = project_bot(batch)
    png = render_image(sheet, assets=args.assets)
    assert png.startswith(b'\x89PNG\r\n\x1a\n')
    warm = query(scratch, 'synthetic-catalog-smoke', publication, current, args.songs, 0)
    assert warm['batchId'] == batch['batchId']
    print(json.dumps(dict(validation='passed', syntheticScores=len(records),
                         catalogRevision=batch['catalogRevision'],
                         candidates=Counter(a['module'] for a in batch['candidatePool']),
                         displayed=len(sheet.action_ids), imageBytes=len(png), cachedBatchReused=True)))


if __name__ == '__main__':
    main()
