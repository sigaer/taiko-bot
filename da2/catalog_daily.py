"""Refresh the daily catalog from public observations and a single live PG revision."""
from copy import deepcopy
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile

from . import runtime
from taiko_bot.catalog_identity import canonical_song_id, identity_map
from taiko_bot.offline.catalog_availability import apply_mainland_snapshot, annotate_availability
from taiko_bot.offline.ourtaiko_catalog import merge_catalog

BASE = Path('/opt/taiko-da2/final-1214/charts')
CALCULATOR = Path('/opt/taiko-da2/tja-runtime/calculate.py')
SONGS, RAW = 'song_data.json', 'song_data_raw.json'
V1, V2 = 'rating_structured_with_ids.json', 'constants_id_v2.csv'
TITLES = 'title_catalog_cache.json'
MAPPING = 'song_id2tjapath.json'
INDEX = 'analyze_result_filtered.json'
PARAMETERS = 'catalog_constants.json'


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def read_catalog():
    with runtime.session('catalog', readonly=True) as cur:
        run = runtime.run_id()
        cur.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
        parent, = cur.fetchone()
        cur.execute('SELECT name,original_bytes FROM catalog.dataset WHERE run_id=%s AND name=ANY(%s)',
                    (run, [SONGS, RAW, V1, V2, TITLES, MAPPING, INDEX, PARAMETERS, 'taiko_song_database.json', 'title_wikitable.json']))
        return parent, {name: bytes(blob).decode('utf-8-sig') if name == V2 else json.loads(bytes(blob))
                        for name, blob in cur}


def write_catalog(parent, documents):
    if not documents:
        return
    rows = list(csv.reader(io.StringIO(documents[V2]))) if V2 in documents else None
    body = [(v if name == V2 else dump(v)).encode() for name, v in documents.items()]
    with runtime.session('catalog') as cur:
        cur.execute('SELECT catalog.publish_daily(%s,%s,%s,%s::jsonb)',
                    (parent, list(documents), body, dump(rows) if rows else None))
        cur.execute('SELECT catalog.append_chart_registry()')
        print('PG catalog published:', ', '.join(documents), 'registered charts:', cur.fetchone()[0])


def isolated(label, compute):
    """As in the daily job, partial upstream outages keep the previous successful data."""
    try:
        return compute()
    except Exception as error:
        print(label, 'kept current data:', type(error).__name__)
        return None


def mainland(current, snapshot):
    from taiko_bot.offline.song_update_task import _merge_wahlap_song_without_roll_metadata
    aliases = identity_map(current)
    national = [{**row, 'id': canonical_song_id(row['id'], aliases)} for row in snapshot['rows']]
    first = {}
    for song in national:
        first.setdefault(song['id'], song)
    songs = []
    for song in current:
        incoming = first.pop(song['id'], None)
        songs.append(_merge_wahlap_song_without_roll_metadata(incoming, song) if incoming else dict(song))
    for song in first.values():
        extra = _merge_wahlap_song_without_roll_metadata(song)
        extra.setdefault('bpm', '-')
        songs.append(extra)
    apply_mainland_snapshot(songs, snapshot, annotate=False)
    return songs, national


def chart_data(current, rows, charts, inputs, root, paths):
    from taiko_bot.offline import song_update_task as task
    from taiko_bot.offline.catalog_resources import enrich_resources
    from taiko_bot.offline.catalog_chart_sync import reconcile_charts
    from taiko_bot.offline.catalog_reconcile import reconcile_catalog
    from taiko_bot.offline.chart_roll_metadata import apply_chart_roll_metadata_overrides
    wiki = inputs.get('wiki') or inputs.get('cached_wiki', [])
    if wiki:
        filtered = [s for s in wiki if str(s.get('songNo', '')).isdigit()]
        merged, _ = task.merge_wiki_songs(rows, wiki, filtered, rows)
    else:
        merged = deepcopy(rows)
    active = {s['id'] for s in rows if s.get('shelf_status') == 0}
    merged, assigned, report = merge_catalog(merged, charts, mainland_ids=active)
    if report['issues'] or len(assigned) != len(charts):
        raise ValueError('ambiguous OurTaiko identities')
    ese = BASE / 'ese'
    mapping = {int(k): v for k, v in paths.items()}
    mapping.update({int(k): v for k, v in inputs.get('mapping', {}).items() if (ese / v).is_file()})
    mapping.update({int(s['id']): s['tja_path'] for s in current
                    if s.get('tja_path') and s.get('resource_source') != 'ourtaiko'})
    if ese.is_dir():
        enrich_resources(merged, charts, assigned, ese, mapping, runtime_root=root)
    result, report = reconcile_catalog(merged, charts, assigned, mapping=mapping, mainland_ids=active)
    if report['redirects']:
        raise ValueError('catalog identity redirects require a corresponding PG history migration')
    snapshot = inputs.get('wahlap')
    if snapshot and wiki:
        evidence = dict(freshness='live', observed_at=datetime.now(timezone.utc).isoformat(), cache_mtime=None)
        if not inputs.get('wiki'):
            evidence = dict(freshness='cache', observed_at=None, cache_mtime=inputs.get('wiki_observed_at'))
        result, _ = annotate_availability(result, snapshot, wiki, evidence)
    elif snapshot:
        apply_mainland_snapshot(result, snapshot, annotate=False)
    by_id = {song['id']: song for song in current}
    for song in result:
        old = by_id.get(song['id'], {})
        song.update({key: old[key] for key in task.ROLL_METADATA_FIELDS if key in old})
    if ese.is_dir():
        summary = reconcile_charts(result, database=wiki, root=root, ese_root=ese, mapping=mapping)
        print('TJA changes:', len(summary['changed']), 'issues:', len(summary['issues']))
    for song in result:
        for index in range(1, 6):
            song.setdefault(f'level_{index}', '-')
        apply_chart_roll_metadata_overrides(song)
    mapping.update({int(s['id']): s['tja_path'] for s in result
                    if s.get('tja_path') and s.get('resource_source') != 'ourtaiko'})
    return result, mapping


def constants(songs, previous, root, mapping, payload):
    from taiko_bot.offline.catalog_constants import compute_constants
    rows = list(csv.DictReader(io.StringIO(previous)))
    updated, report = compute_constants(
        songs, calculator=CALCULATOR, tja_root=BASE / 'ese', runtime_root=root,
        payload=payload,
        existing_rows=rows, mapping={str(k): v for k, v in mapping.items()})
    print('V2', report)
    return updated if list(csv.reader(io.StringIO(previous))) != list(csv.reader(io.StringIO(updated))) else None


def title_relations(titles, songs, wiki):
    from extract_title_song_relations import build_relations
    return build_relations(wiki, api_payload=titles, song_catalog=songs)


def with_wiki_cache(previous, inputs):
    """Keep the last complete PG input distinct from a successful network read."""
    current = previous[SONGS]
    if not inputs.get('wiki'):
        cached = previous.get('taiko_song_database.json')
        if isinstance(cached, list) and cached and all(isinstance(row, dict) for row in cached):
            records = (song.get('arcade_availability', {}).get('overseas', {}) for song in current)
            stamp = next((r.get('observed_at') or r.get('cache_mtime') for r in records
                          if r.get('observed_at') or r.get('cache_mtime')), None)
            print('Wiki unavailable, reusing the last complete PG input')
            return dict(inputs, cached_wiki=cached, wiki_observed_at=stamp)
    return inputs


def update_songs(previous, inputs, charts, documents):
    from taiko_bot.offline import song_update_task as task
    from taiko_bot.offline.song_positions import position_snapshot
    current = previous[SONGS]
    inputs = with_wiki_cache(previous, inputs)
    if 'wahlap' in inputs:
        rows, national = mainland(current, inputs['wahlap'])
        if 'pages' in inputs:
            positions = isolated('positions', lambda: position_snapshot(national, official_pages=inputs['pages']))
            if positions:
                documents['cn_song_positions.json'] = positions[0]
                print('positions:', len(positions[2]), '/', len(positions[1]))
    else:
        rows = deepcopy(current)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'assets/catalog_sources').mkdir(parents=True)
        (root / 'assets/catalog_sources/ourtaiko').symlink_to(BASE / 'ourtaiko')
        songs, mapping = chart_data(current, rows, charts, inputs, root, previous[MAPPING])
        payload = deepcopy(previous[PARAMETERS])

        def calculate():
            content = constants(songs, previous[V2], root, mapping, payload)
            documents[PARAMETERS] = payload
            return content

        v2 = isolated('V2', calculate)
        if v2:
            documents[V2] = v2
    # Preserve manual changes to maintained fields, including edits between two
    # official refreshes. Keep the API fields separately for the next comparison.
    raw_by_id = {s['id']: s for s in previous[RAW]}
    maintained = {s['id']: s for s in current}
    fresh = {s['id']: s for s in rows}
    raw = []
    for song in songs:
        sid = song['id']
        old, old_raw = maintained.get(sid, {}), raw_by_id.get(sid, {})
        raw_song = deepcopy(fresh.get(sid, song))
        for key, value in old.items():
            if key in old_raw and old_raw[key] != value and key in ('song_name', 'song_name_jp', 'subtitle', 'type', 'bpm', 'tag', 'artists'):
                song[key] = value
                raw_song[key] = old_raw[key]
        for index in range(1, 6):
            raw_song.setdefault(f'level_{index}', '-')
        raw.append(raw_song)
    documents.update({SONGS: songs, RAW: raw, 'ourtaiko_charts.json': charts})
    mapping.update({int(s['id']): s['tja_path'] for s in songs
                    if s.get('tja_path') and s.get('resource_source') != 'ourtaiko'})
    documents[MAPPING] = {str(k): v for k, v in sorted(mapping.items())}
    if inputs.get('wiki'):
        documents['taiko_song_database.json'] = inputs['wiki']
    from taiko_bot.offline.merge_index import compute_pattern_index
    patterns = isolated('patterns', lambda: compute_pattern_index(
        songs, BASE / 'ese', mapping, previous[INDEX], allow_partial=True))
    if patterns and patterns[1]['matched_song_count']:
        documents[INDEX] = patterns[0]
        print('Pattern index:', patterns[1]['matched_song_count'], 'retained:',
              len(patterns[1]['retained_song_ids']), 'unmatched:', len(patterns[1]['skipped_song_ids']))
    print('songs:', len(songs), 'available:', sum(int(s['shelf_status']) == 0 for s in songs))
    rating = previous[V1]
    changed = task._fill_missing_rating_song_ids(rating['songs'], songs)
    changed += task._refresh_rating_song_local_metadata(rating['songs'], songs)
    if changed:
        documents[V1] = rating


def publish(inputs, charts):
    parent, previous = read_catalog()
    documents = {}
    update_songs(previous, inputs, charts, documents)
    if 'titles' in inputs:
        titles = {'titles': inputs['titles']}
        relations = isolated('relations', lambda: title_relations(titles, documents[SONGS], previous['title_wikitable.json']))
        if relations:
            documents.update({TITLES: titles, 'title_song_relations.json': relations})
            print('titles:', len(inputs['titles']))
    write_catalog(parent, documents)
