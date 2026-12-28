from collections import Counter

from fuzzywuzzy import fuzz
from taiko_application.query.song_matching import normalize_song_query
from taiko_application.song_choices import MAX_SONG_CANDIDATES
from sakura_taiko_core.chart import identity
from .config import profile, root
from .resolve import resolve_query
from .catalog import dataset, catalog_request, get_snapshot
from .dojo_query import parse_dojo_song_reference, query_dojo_song


def query_with_mode(query, **kwargs):
    reference = parse_dojo_song_reference(query)
    if reference is not None:
        snapshot = get_snapshot()
        return query_dojo_song(reference, root() / 'songs', snapshot.index, snapshot.legacy)
    if profile() == 'client':
        from .client_provider import _query_music_with_mode
        return _query_music_with_mode(query, **kwargs)
    return get_snapshot().query(query, fuzz.ratio, **kwargs)


def resolve(raw, stripped, *, for_chart=True):
    with catalog_request():
        rows, mode = resolve_query(raw, stripped, query_with_mode)
        if for_chart and raw.startswith('里') and raw != stripped:
            return get_snapshot().inner_oni_matches(rows, mode)
        return rows


def choice_rows(rows, *, inner=False):
    if not 1 < len(rows) <= MAX_SONG_CANDIDATES:
        return rows
    keys = [normalize_song_query(row[1]) for row in rows]
    counts = Counter(keys)
    if len(counts) == len(rows):
        return rows
    labels = get_snapshot().version_labels
    choices = []
    for row, key in zip(rows, keys):
        pair = labels.get(int(row[0])) if counts[key] > 1 and str(row[0]).isdecimal() else None
        label = pair[int(inner)] if pair else ''
        choices.append([row[0], f'{row[1]}（{label}）', *row[2:]] if label else row)
    return choices


def resolve_song_choices(raw, stripped):
    with catalog_request():
        rows = resolve(raw, stripped)
        return choice_rows(rows, inner=raw.startswith('里') and raw != stripped)


def rejected_fuzzy(rows):
    fuzzy = bool(rows) and len(rows) == 1 and len(rows[0]) >= 3 and isinstance(rows[0][2], (int, float))
    if not fuzzy:
        return False
    value = float(rows[0][2])
    if value > 1:
        value /= 100
    return profile() == 'client' or value < .75


def brief(song_id):
    snapshot = get_snapshot()
    index = snapshot.index
    sid = snapshot.song_id(song_id)
    text = index.briefs.get(sid, '')
    if sid in index.untitled_ids:
        text = f'【ID{song_id}】' + text[len(f'【ID{sid}】'):]
    return text


def asset_ready():
    if profile() == 'client':
        from taiko_bot.public_data import ensure_asset_resource_available
        from taiko_bot.settings import get_settings
        return ensure_asset_resource_available(('fumens-assets',), get_settings())
    return True, ''


def aliases(song_id):
    if profile() == 'client':
        from .client_provider import is_song_id_publicly_visible
        if not is_song_id_publicly_visible(song_id):
            return '', []
    snapshot = get_snapshot()
    sid = snapshot.song_id(song_id)
    if profile() == 'center':
        ids = identity.group_ids_for_query(song_id=sid, groups_by_id=snapshot.index.groups_by_id,
                                           groups_by_title=snapshot.index.groups_by_title)
        sid = min(ids) if ids else sid
    title, values = snapshot.aliases.get(sid, ('', ()))
    return title, list(values)


def _position_index():
    from taiko_bot.song_positions import INDEX_NAME, load_index
    return load_index(root() / 'songs' / INDEX_NAME)


def resolve_position(raw, stripped):
    if profile() != 'center':
        return resolve(raw, stripped, for_chart=False), None
    from .position_search import resolve_national_position
    with catalog_request():
        payload = _position_index()
        rows = resolve_national_position(raw, stripped, get_snapshot(), payload, query_with_mode)
        return rows, payload


def position(song_id, *, payload=None):
    if profile() == 'center':
        from taiko_bot.song_positions import find_position
        if payload is None:
            payload = _position_index()
        from da2 import catalog as pg
        if pg.run_id():
            row = pg.song(song_id)
        else:
            rows = dataset(root() / 'songs/song_data.json')
            row = next((s for s in rows if s.get('id') == int(song_id) or int(song_id) in s.get('legacy_ids', ())), None)
        if row is None:
            return None
        title = row.get('song_name') or row.get('song_name_jp') or f'ID{song_id}'
        return find_position(payload, int(row['id']), title)
    from sakura_taiko_core.chart import position as core
    rows = dataset(root()/'songs/song_data.json')
    options = {'profile': 'position-client-20261010'} if profile() == 'client' else {}
    catalog = core.build_song_catalog(rows, **options)
    return core.get_song_position_by_id(song_id, catalog=catalog, **options)


def note_counts():
    return dataset(root() / 'songs/tja_note_counts.json')


def alias_assets_ready():
    if profile() == 'client':
        from taiko_bot.public_data import ensure_asset_resource_available
        from taiko_bot.settings import get_settings
        return ensure_asset_resource_available(('core-assets',), get_settings())
    return True, ''
