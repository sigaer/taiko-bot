"""Network collectors receive only public rows. Only the PG publisher writes live catalog data."""
from contextlib import redirect_stdout
from io import StringIO
import json
import sys

from . import catalog_store, runtime
from .catalog_daily import SONGS, V1, dump, write_catalog
from .slim import catalog as slim_catalog

BRANCH = 'branch_audio_manifest.json'
SCORES = 'song_score.json'
STREAM = 'taiko_goku_all_levels_stream.json'
LINES = 'taiko_goku_onis.json'


def project(task):
    names = {'rating': [SONGS, V1, SCORES], 'scores': [SONGS, SCORES, STREAM], 'images': [SONGS],
             'audio': [SONGS], 'song-mirror': [SONGS], 'branch-mirror': [BRANCH], 'v1-mirror': [V1]}[task]
    with runtime.session('catalog', readonly=True) as cur:
        run = runtime.run_id()
        cur.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
        parent, = cur.fetchone()
        songs, _raw = slim_catalog.catalogue_rows(cur)
        regular = [name for name in names if name not in (SONGS, V1)]
        cur.execute('SELECT name, original_bytes FROM catalog.dataset WHERE run_id=%s AND name=ANY(%s)',
                    (run, regular))
        source = {k: json.loads(bytes(v)) for k, v in cur}
        if SONGS in names:
            source[SONGS] = songs
        if V1 in names:
            source[V1] = catalog_store.rating_document(cur)
        return {'parent': parent, 'source': source}


def collect(task, data):
    from taiko_bot.offline import song_update_task as old
    songs, scores = data[SONGS], data[SCORES]
    if task == 'rating':
        old.refresh_rating_entries(songs, data[V1], old.confirmed_rating_levels(scores))
        return {V1: data[V1]}
    if task == 'scores':
        from sakura_taiko_core.chart.scoreline_dataset import build_scoreline_dataset
        merged = old.refresh_score_rows(songs, scores)
        unified, matched = build_scoreline_dataset(merged, songs, data[STREAM])
        print('Wiki scores', len(merged), 'matched', matched, 'lines', len(unified), file=sys.stderr)
        return {SCORES: merged, LINES: unified}
    raise ValueError('unknown target')


def commit(task, batch):
    docs = batch['updated']
    expected = {'rating': {V1}, 'scores': {SCORES, LINES}, 'audio': {BRANCH}}[task]
    if set(docs) != expected or any(not v for v in docs.values()):
        raise ValueError('incomplete public catalog result')
    if task == 'rating' and not docs[V1].get('songs'):
        raise ValueError('empty ratings')
    if task == 'audio' and not docs[BRANCH].get('songs'):
        raise ValueError('empty branch manifest')
    write_catalog(batch['parent'], docs)
    if task == 'audio' and batch['failed']:
        print('Some audio files were unavailable. Retained previous OSS manifest.', file=sys.stderr)
        raise SystemExit(2)


def main(task, action):
    if action == 'project':
        print(dump(project(task)))
        return
    batch = json.load(sys.stdin)
    if action == 'collect':
        # The standalone collector prints per-chart diagnostics. The transport
        # stream must contain only the public result and never proxy addresses.
        with redirect_stdout(StringIO()):
            updated = collect(task, batch['source'])
        print(dump({'parent': batch['parent'], 'updated': updated}))
    elif action == 'commit':
        commit(task, batch)
    else:
        raise ValueError('invalid operation')


if __name__ == '__main__':
    main(*sys.argv[1:])
