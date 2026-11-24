import json
from taiko_bot.catalog.reader import project_song_rows
from fuzzywuzzy import fuzz
from sakura_taiko_core.chart import identity
from taiko_application.query import SongQueryContext
from .config import profile, root
from .resolve import resolve_query
from .catalog import catalog_request, get_snapshot


def query_with_mode(query, **kwargs):
    if profile() == 'client':
        from .client_provider import _query_music_with_mode
        return _query_music_with_mode(query, **kwargs)
    return get_snapshot().query(query, fuzz.ratio, **kwargs)


def resolve(raw, stripped):
    with catalog_request():
        return resolve_query(raw, stripped, query_with_mode)


def rejected_fuzzy(rows):
    fuzzy = bool(rows) and len(rows) == 1 and len(rows[0]) >= 3 and isinstance(rows[0][2], (int, float))
    if not fuzzy:
        return False
    value = float(rows[0][2])
    if value > 1:
        value /= 100
    return profile() == 'client' or value < .75


def brief(song_id):
    index = get_snapshot().index
    sid = int(song_id)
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
    from taiko_bot.catalog.reader import capture
    payload = capture().data['searchAliases']
    if profile() == 'client':
        for entry in payload:
            if str(entry.get('id')) == str(song_id):
                return entry.get('song_name_jp') or '', entry.get('aliases') or []
        return '', []
    from taiko_application.query import query_aliases
    by_id, by_title = {}, {}
    if isinstance(payload, list):
        songs = project_song_rows()
        _, by_id, by_title = identity.build_group_maps(songs)
    title, values, _ = query_aliases(SongQueryContext(songs=(), aliases=payload,
        groups_by_id=by_id, groups_by_title=by_title, similarity=lambda a,b:0,
        song_id=song_id, explicit_alias_id=False))
    return title, values


def position(song_id):
    from taiko_bot.catalog.reader import capture
    from taiko_bot.song_positions import find_position,PositionIndexUnavailable
    view=capture();sid=int(song_id)
    row=next((row for row in view.data['songs'] if row['id']==sid or sid in row.get('legacy_ids',[])),None)
    if row is None:return None
    payload=view.data.get('positions',{}).get('index')
    if payload is None:raise PositionIndexUnavailable('Snapshot position metadata unavailable')
    return find_position(payload,int(row['id']),row.get('song_name') or row.get('song_name_jp') or f'ID{sid}')


def note_counts():
    with (root()/'songs/tja_note_counts.json').open('r') as handle:
        return json.load(handle)


def alias_assets_ready():
    if profile() == 'client':
        from taiko_bot.public_data import ensure_asset_resource_available
        from taiko_bot.settings import get_settings
        return ensure_asset_resource_available(('core-assets',), get_settings())
    return True, ''
