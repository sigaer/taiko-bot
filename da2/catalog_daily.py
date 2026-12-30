"""Refresh the daily catalog from public observations and a single live PG revision."""
from copy import deepcopy
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile

from . import catalog_store, runtime
from .catalog_titles import rename_ratings, rename_shared_titles, sync_wiki_titles
from .slim import catalog as slim_catalog
from taiko_bot.catalog_identity import canonical_song_id, identity_map
from taiko_bot.offline.catalog_availability import (
    apply_mainland_snapshot, annotate_availability, chart_levels, retain_mainland,
)
from taiko_bot.offline.ourtaiko_catalog import bind_arcade_numbers, merge_catalog

BASE = Path('/opt/taiko-da2/runtime/charts').resolve()
CALCULATOR = Path('/opt/taiko-da2/tja-runtime/calculate.py')
SONGS, RAW = 'song_data.json', 'song_data_raw.json'
V1, V2 = 'rating_structured_with_ids.json', 'constants_id_v2.csv'
TITLES = 'title_catalog_cache.json'
MAPPING = 'song_id2tjapath.json'
INDEX = 'analyze_result_filtered.json'
PARAMETERS = 'catalog_constants.json'
WIKI = 'taiko_song_database.json'


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def read_catalog():
    with runtime.session('catalog', readonly=True) as cur:
        run = runtime.run_id()
        cur.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
        parent, = cur.fetchone()
        merged, raw = slim_catalog.catalogue_rows(cur)
        documents = {SONGS: merged, RAW: raw}
        documents.update(catalog_store.read_shared_documents(cur, [
            TITLES, MAPPING, INDEX, PARAMETERS, WIKI,
            'title_wikitable.json', 'title_song_relations.json', 'cn_song_positions.json',
            'ourtaiko_charts.json',
        ]))
        documents[V1] = catalog_store.rating_document(cur)
        documents[V2] = catalog_store.constants_csv(cur)
        return parent, documents


def write_catalog(parent, documents, *, renames=None):
    if not documents:
        return
    if (SONGS in documents) != (RAW in documents):
        raise ValueError("song catalog and raw catalog must be published together")
    other = {name: value for name, value in documents.items() if name not in (SONGS, RAW)}
    with runtime.session('catalog') as cur:
        run = runtime.run_id()
        if SONGS in documents:
            songs, raw = documents[SONGS], documents[RAW]
        else:
            songs, raw = slim_catalog.catalogue_rows(cur)
        if V2 in documents:
            constants = documents[V2]
        else:
            constants = catalog_store.constants_csv(cur)
        if 'ourtaiko_charts.json' in documents:
            charts = documents['ourtaiko_charts.json']
        else:
            cur.execute("SELECT attributes FROM da2_catalog.shared_item WHERE name=%s ORDER BY ordinal",
                        ('ourtaiko_charts.json',))
            charts = []
            for (value,) in cur:
                if isinstance(value, list):
                    charts.extend(value)
                elif isinstance(value, dict):
                    charts.append(value)
        slim_catalog.upsert(
            cur, songs, constants=constants, raw_songs=raw,
            ourtaiko_charts=charts, aliases=identity_map(songs),
        )
        rating = documents.get(V1)
        if renames:
            other.update(rename_shared_titles(cur, renames))
            if rating is None:
                rating = catalog_store.rating_document(cur)
            rename_ratings(rating['songs'], renames)
        if rating is not None:
            catalog_store.write_rating(cur, rating)
        catalog_store.write_shared_documents(
            cur, {name: value for name, value in other.items() if name not in (V1, V2)}
        )
        core_revision = slim_catalog.revision_digest(songs, raw)
        cur.execute('SELECT da2_catalog.publish_release(%s,%s)', (parent, core_revision))
        cur.execute('SELECT catalog.refresh_growth_model_slim(%s)', (core_revision,))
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
    from taiko_bot.offline.wahlap_catalog import validate_snapshot
    validate_snapshot(snapshot)
    aliases = identity_map(current)
    national = [{**row, 'id': canonical_song_id(row['id'], aliases)} for row in snapshot['rows']]
    first = {}
    for song in national:
        first.setdefault(song['id'], song)
    # A success response with a truncated total can pass all page checks.
    # Do not use it as evidence that most previously listed songs disappeared.
    listed = {s['id'] for s in current if str(s.get('shelf_status')) == '0'}
    if len(listed - first.keys()) > len(listed & first.keys()) or any(not chart_levels(s) for s in national):
        raise ValueError('Incomplete Wahlap roster or missing course levels')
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


def admit_redirects(current, redirects):
    """Admit a redirect only when its old number was never a catalogue identity.

    An upstream source may start listing an existing song under a new number.
    That number has no charts, so no stored score can belong to it, and it is
    recorded as a legacy ID of the song. A redirect of a catalogue entry or of
    an existing legacy ID would move stored history and is never automatic.
    """
    known = {int(song['id']) for song in current} | set(identity_map(current))
    if any(int(old) in known for old in redirects):
        raise ValueError('catalog identity redirects require a corresponding PG history migration')
    for old, target in sorted(redirects.items()):
        print('new upstream number', old, 'recorded for song', target)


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
    admit_redirects(current, report['redirects'])
    snapshot = inputs.get('wahlap')
    if snapshot is None:
        retain_mainland(result, current)
    if wiki:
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
        cached = previous.get(WIKI)
        if isinstance(cached, list) and cached and all(isinstance(row, dict) for row in cached):
            records = (song.get('arcade_availability', {}).get('overseas', {}) for song in current)
            stamp = next((r.get('observed_at') or r.get('cache_mtime') for r in records
                          if r.get('observed_at') or r.get('cache_mtime')), None)
            print('Wiki unavailable, reusing the last complete PG input')
            return dict(inputs, cached_wiki=cached, wiki_observed_at=stamp)
    return inputs


def maintained_fields(previous, rows, songs, snapshot):
    """Keep local corrections and record the actual upstream value for the next refresh."""
    from taiko_bot.regional_progress import valid_star
    raw_by_id = {s['id']: s for s in previous[RAW]}
    maintained = {s['id']: s for s in previous[SONGS]}
    fresh = {s['id']: s for s in rows}
    raw = []
    for song in songs:
        sid = song['id']
        old, old_raw = maintained.get(sid, {}), raw_by_id.get(sid, {})
        incoming = fresh.get(sid, song)
        national = snapshot and str(incoming.get('shelf_status')) == '0'
        source = deepcopy(incoming if national or not old_raw else old_raw)
        source['shelf_status'] = song['shelf_status']
        source['arcade_availability'] = song['arcade_availability']
        for key in ('song_name', 'song_name_jp', 'subtitle', 'type', 'bpm', 'tag', 'artists'):
            if key in old_raw and key in old and old_raw[key] != old[key]:
                song[key] = old[key]
            elif national and key in incoming and incoming[key] != old_raw.get(key):
                song[key] = incoming[key]
        for index in range(1, 6):
            key = f'level_{index}'
            source.setdefault(key, '-')
            # Wiki/TJA can cover additional courses and revisions. Only carry a
            # change to an existing matching course through from the CN API.
            level = valid_star(source[key])
            if national and level and level != valid_star(old_raw.get(key)):
                if not old or valid_star(old.get(key)) == valid_star(old_raw.get(key)):
                    song[key] = level
        raw.append(source)
    return raw


def validate_projection(previous, songs, constants_csv):
    """A course may lack a constant. A constant must identify exactly one course."""
    from taiko_bot.offline.catalog_constants import DIFFICULTIES
    by_id = {int(row['id']): chart_levels(row) for row in songs}
    # identity_map rejects a legacy ID that is still an entry, so with every
    # previous entry present a new legacy ID is a number the catalogue never had.
    aliases = identity_map(songs)
    numbers = {int(row['id']): row.get('nijiiro_id') for row in songs}
    if any(row.get('nijiiro_id') and numbers.get(int(row['id'])) != row['nijiiro_id'] for row in previous):
        raise ValueError('Reassigned arcade identity')
    if (len(by_id) != len(songs) or any(int(s['id']) not in by_id for s in previous)
            or any(aliases.get(old) != target for old, target in identity_map(previous).items())):
        raise ValueError('Ambiguous or reassigned song identity')
    seen = set()
    for row in csv.DictReader(io.StringIO(constants_csv)):
        sid = int(row['id'])
        level = DIFFICULTIES.get(row['difficulty'])
        if not level or str(level) not in by_id.get(sid, {}) or (sid, level) in seen:
            raise ValueError('Missing chart or duplicate V2 constant')
        seen.add((sid, level))
    if not seen:
        raise ValueError('Empty V2 chart catalog')


def update_songs(previous, inputs, charts, documents):
    from taiko_bot.offline import song_update_task as task
    from taiko_bot.offline.song_positions import position_snapshot
    current = bind_arcade_numbers(previous[SONGS], charts)
    inputs = with_wiki_cache(previous, inputs)
    snapshot = inputs.get('wahlap')
    observation = isolated('Wahlap', lambda: mainland(current, snapshot)) if snapshot else None
    if observation:
        rows, national = observation
        if 'pages' in inputs:
            positions = isolated('positions', lambda: position_snapshot(national, official_pages=inputs['pages']))
            if positions:
                documents['cn_song_positions.json'] = positions[0]
                print('positions:', len(positions[2]), '/', len(positions[1]))
    else:
        inputs = dict(inputs, wahlap=None)
        rows = deepcopy(current)
        retain_mainland(rows, current)
    renames = sync_wiki_titles(rows, previous[RAW], previous.get(WIKI), inputs.get('wiki'))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'assets/catalog_sources').mkdir(parents=True)
        (root / 'assets/catalog_sources/ourtaiko').symlink_to(BASE / 'ourtaiko')
        songs, mapping = chart_data(current, rows, charts, inputs, root, previous[MAPPING])
        raw = maintained_fields(previous, rows, songs, inputs.get('wahlap'))
        for source in raw:
            if source['id'] in renames:
                renames[source['id']].apply(source, 'song_name_jp', 'song_name')
        payload = deepcopy(previous[PARAMETERS])

        def calculate():
            content = constants(songs, previous[V2], root, mapping, payload)
            if any(value != previous[PARAMETERS].get(key) for key, value in payload.items() if key != 'generatedAt'):
                documents[PARAMETERS] = payload
            return content

        v2 = isolated('V2', calculate)
        if v2:
            documents[V2] = v2
    validate_projection(previous[SONGS], songs, documents.get(V2, previous[V2]))
    documents.update({SONGS: songs, RAW: raw, 'ourtaiko_charts.json': charts})
    mapping.update({int(s['id']): s['tja_path'] for s in songs
                    if s.get('tja_path') and s.get('resource_source') != 'ourtaiko'})
    documents[MAPPING] = {str(k): v for k, v in sorted(mapping.items())}
    if inputs.get('wiki'):
        documents[WIKI] = inputs['wiki']
    from taiko_bot.offline.merge_index import compute_pattern_index
    patterns = isolated('patterns', lambda: compute_pattern_index(
        songs, BASE / 'ese', mapping, previous[INDEX], allow_partial=True))
    if patterns and patterns[1]['matched_song_count']:
        documents[INDEX] = patterns[0]
        print('Pattern index:', patterns[1]['matched_song_count'], 'retained:',
              len(patterns[1]['retained_song_ids']), 'unmatched:', len(patterns[1]['skipped_song_ids']))
    print('songs:', len(songs), 'available:', sum(int(s['shelf_status']) == 0 for s in songs))
    rating = deepcopy(previous[V1])
    changed = task._fill_missing_rating_song_ids(rating['songs'], songs)
    changed += task._refresh_rating_song_local_metadata(rating['songs'], songs)
    if changed:
        documents[V1] = rating
    return renames


def update_title_documents(previous, inputs, documents):
    # A missed login must not strand song links when only the song catalog changed.
    fresh = inputs.get("titles")
    titles = {"titles": fresh} if fresh else previous[TITLES]
    relations = isolated("relations", lambda: title_relations(
        titles, documents[SONGS], previous["title_wikitable.json"]))
    if relations:
        documents["title_song_relations.json"] = relations
        if fresh:
            documents[TITLES] = titles
        print("titles:", len(titles["titles"]), "official" if fresh else "last confirmed")


def publish(inputs, charts):
    parent, previous = read_catalog()
    documents = {}
    renames = update_songs(previous, inputs, charts, documents)
    update_title_documents(previous, inputs, documents)
    # Skip unchanged large datasets instead of rewriting their rows and history.
    changed = {name: value for name, value in documents.items() if value != previous.get(name)}
    # PG compares the ID order of the maintained catalog and its raw input.
    if SONGS in changed or RAW in changed:
        changed.update({SONGS: documents[SONGS], RAW: documents[RAW]})
    write_catalog(parent, changed, renames=renames)
