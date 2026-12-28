"""Name lookup for cabinet positions only, using the current national roster."""
from taiko_application.query.song_matching import normalize_song_query

from .dojo_query import parse_dojo_song_reference
from .resolve import resolve_query


def _matches(index, key, eligible, allow_partial):
    # Filter before grouping. A group's default version may be overseas only.
    def hits(rows):
        ids = dict.fromkeys(int(row[0]) for row in rows if str(row[0]).isdecimal())
        return [[sid, index.id_to_title[sid]] for sid in ids if sid in eligible]

    literal = key.strip().lower()
    normalized = normalize_song_query(key)
    for table, token, mode in (
        (index.literal_names, literal, 'exact_name'),
        (index.literal_aliases, literal, 'exact_alias'),
        (index.normalized_names, normalized, 'exact_name'),
        (index.normalized_aliases, normalized, 'exact_alias'),
    ):
        rows = hits(table.get(token, ()))
        if rows:
            return rows, mode
    if allow_partial and normalized:
        for table, mode in ((index.normalized_names, 'partial_name'),
                            (index.normalized_aliases, 'partial_alias')):
            rows = hits(row for text, entries in table.items() if normalized in text for row in entries)
            if rows:
                return rows, mode
    return [], None


def resolve_national_position(raw, stripped, snapshot, payload, query_with_mode):
    index = snapshot.index
    # An explicit ID or a dojo slot identifies one chart, even off the roster.
    token = normalize_song_query(stripped or raw)
    number = token.removeprefix('id')
    if number.isdecimal():
        sid = snapshot.song_id(number)
        if sid in index.id_to_title:
            return [[sid, index.id_to_title[sid]]]
        if token.startswith('id'):
            return []
    if parse_dojo_song_reference(stripped or raw) is not None:
        return query_with_mode(stripped or raw)[0]

    national = {sid for category in payload['categories'].values()
                for values in category.values() for sid in values}
    national.intersection_update(index.id_to_title)

    def lookup(text, *, allow_partial=True, allow_fuzzy=True):
        return _matches(index, text, national, allow_partial)

    rows, _ = resolve_query(raw, stripped, lookup)
    if rows:
        return rows

    # Keep the existing unlisted-song response and typo recovery when no
    # national title or alias matches. Prefer national hits among homophones.
    rows, _ = resolve_query(raw, stripped, query_with_mode)
    return [row for row in rows if row[0] in national] or rows
