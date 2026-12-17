"""Reference catalog projection. Missing chart facts remain unknown."""
from taiko_bot.catalog_identity import identity_map, canonical_song_id

METRICS = ('high_score', 'good_cnt', 'ok_cnt', 'ng_cnt', 'combo_cnt', 'pound_cnt',
           'best_score_rank', 'stage_cnt', 'clear_cnt', 'full_combo_cnt', 'dondaful_combo_cnt')


def integer(value):
    if isinstance(value, bool):
        raise ValueError('boolean is not an integer')
    if type(value) is int or (isinstance(value, str) and value.isascii() and value.isdecimal()):
        result = int(value)
        if -(2**63) <= result < 2**63:
            return result
    raise ValueError('invalid integer')


def optional_integer(value):
    try:
        return integer(value)
    except ValueError:
        return None


def at(song, name, course):
    values = song.get(name)
    return values[course-1] if isinstance(values, list) and len(values) >= course else None


def project_catalog(songs):
    if not isinstance(songs, list) or not songs:
        raise ValueError('empty catalog')
    by_id = {}
    charts = {}
    identifiers = set()
    for song in songs:
        sid = integer(song['id'])
        if sid in by_id:
            raise ValueError('duplicate catalog ID')
        by_id[sid] = song
        identifiers.add(('local', str(sid), sid))
        for namespace, values in (
            ('legacy', song.get('legacy_ids', [])),
            ('ourtaiko', song.get('ourtaiko_ids', [])),
            ('official', [song.get('official_id')]),
            ('nijiiro', [song.get('nijiiro_id')]),
        ):
            for value in values:
                if value is not None and str(value) != '':
                    identifiers.add((namespace, str(value), sid))
        # level_N describes the runtime single-player chart. OurTaiko adds duet sides.
        for course in range(1, 6):
            stars = optional_integer(song.get(f'level_{course}'))
            if stars is None or stars == 0:
                continue
            if not 1 <= stars <= 10:
                raise ValueError('invalid catalog stars')
            notes = optional_integer(at(song, 'max_combo', course))
            if notes is not None and notes < 0:
                raise ValueError('negative chart notes')
            charts[sid, course, 'single'] = (stars, notes, {
                name: at(song, name, course) for name in
                ('max_combo', 'roll_times', 'roll_time', 'balloons', 'balloon_num')})
        for item in song.get('ourtaiko_difficulties', []):
            course, stars, side = integer(item['difficulty']), integer(item['level']), item['side']
            if not 1 <= course <= 5 or not 1 <= stars <= 10 or side not in ('single', 'p1', 'p2'):
                raise ValueError('invalid OurTaiko course')
            key = (sid, course, side)
            if side == 'single' and key in charts:
                # Preserve possible upstream disagreements inside song.metadata.
                continue
            if key in charts:
                raise ValueError('ambiguous duet course')
            charts[key] = (stars, None, item)
    return by_id, charts, sorted(identifiers), identity_map(songs)


def project_score(row, charts, aliases):
    if not isinstance(row, dict):
        return None, 'non_object_score'
    try:
        sid = integer(canonical_song_id(integer(row['song_no']), aliases))
        course = integer(row['level'])
    except (ValueError, KeyError, TypeError):
        return None, 'invalid_song_or_course'
    key = sid, course, 'single'
    if key not in charts:
        return None, 'missing_catalog_chart'
    metrics = []
    for name in METRICS:
        value = row.get(name)
        # Preserve unsupported upstream representations in raw_row, rather than inventing zero.
        metrics.append(value if type(value) is int and -(2**63) <= value < 2**63 else None)
    return (*key, *metrics), None
