"""Read-only public catalog inputs and fixed host presentation profiles."""
import json
from functools import lru_cache
from taiko_application.query import ConstantQueryContext, PaginationContext
from taiko_application.query import constant
from .config import root, profile

def _load_song_index():
    from taiko_bot.catalog.reader import song_index
    return song_index()

def _load_rating_entries():
    from taiko_bot.public_catalog_cache import load_public_json
    payload=load_public_json(root()/'songs/rating_structured_with_ids.json')
    songs=payload.get('songs') or {}
    return list(songs.values()) if isinstance(songs,dict) else songs if isinstance(songs,list) else []

def query_charts_by_const(value, *, include_shelf_status=False):
    index = _load_song_index()
    entries = _load_rating_entries()
    return constant.query_charts_by_const(ConstantQueryContext(index,entries,value,include_shelf_status))

def paginate_rows(rows, *, page, page_size=25):
    return constant.paginate_rows(PaginationContext(rows,page,page_size))

def pattern_data():
    relative = 'songs/analyze_result_filtered.json'
    try:
        with (root()/relative).open(encoding='utf-8') as handle:
            return json.load(handle)
    except OSError as error:
        # Keep the old public input filename in propagated diagnostics.
        error.filename = relative
        raise

def renderer():
    if profile()=='center':
        from . import constant_center_renderer as renderer
    else:
        from . import constant_client_renderer as renderer
    return renderer
