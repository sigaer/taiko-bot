"""Project last-good structures onto current public chart availability and metadata."""
from .cn_shelf import offered_stars
from .public_materials import read_json as read


def charts_for(merged, raw, *, availability=offered_stars):
    metadata = {int(row['id']): row for row in merged}
    for cid, stars in availability(merged, raw).items():
        _, song, _, course = cid.split(':')
        song, course = int(song), int(course)
        meta = metadata[song]
        counts = meta.get('max_combo') or []
        notes = counts[course - 1] if course <= len(counts) else None
        yield dict(id=cid, song=song, course=course, title=meta.get('song_name') or cid,
                   stars=stars, notes=int(notes) if str(notes).isdecimal() else None,
                   path=meta.get('tja_path') or '')


def current_structures(index, songs, *, availability=offered_stars):
    """Withdraw only charts whose known semantics changed; never compare catalog hashes."""
    merged, raw = (read(songs / name) for name in ('song_data.json', 'song_data_raw.json'))
    result = {}
    for chart in charts_for(merged, raw, availability=availability):
        row = index.get(chart['id'])
        if row is None or any(row.get(k) != chart[k] for k in ('song', 'course', 'stars')):
            continue
        if chart['notes'] is not None and row.get('notes') != chart['notes']:
            continue
        if chart['path'] and row.get('path') != chart['path']:
            continue
        result[chart['id']] = dict(row, title=chart['title'])
    return result
