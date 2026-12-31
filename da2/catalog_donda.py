"""Taiko Wiki's ★10 Donderful Combo table, shared by Bot and Viewer."""
import re

from taiko_bot.catalog_identity import canonical_song_id, identity_map

from . import catalog_store, runtime

URL = 'https://taiko.wiki/api/v1/diffchart?type=dfc&level=10'
NAME = 'music_donda_list.json'
GROUPS = {'SS': 'SS', **{
    prefix + rank: label + rank
    for rank in ('S+', 'S', 'A+', 'A', 'B', 'C', 'D', 'E', 'F')
    for prefix, label in (('i', '地力'), ('p', '個人差'))
    if rank != 'F' or prefix == 'i'
}}
BRANCH = re.compile(r'【((?:開幕)?(?:普通|玄人|達人)(?:→(?:普通|玄人|達人))?)】$')


def _row(item, catalog, aliases):
    if not isinstance(item, dict) or item.get('difficulty') not in ('oni', 'ura'):
        raise ValueError('invalid DFC course')
    number, title = item.get('songNo'), item.get('title')
    if not re.fullmatch(r'[1-9][0-9]*', str(number)) or not isinstance(title, str) or not title.strip():
        raise ValueError('invalid DFC song')
    sid = canonical_song_id(number, aliases)
    song = catalog.get(sid, {})
    ura = item['difficulty'] == 'ura'
    if str(song.get('level_5' if ura else 'level_4')) != '10':
        raise ValueError(f'no matching ten-star chart for {sid}/{item["difficulty"]}')
    # The public format encodes course in the title. Preserve separate branch
    # rankings even when the game only exposes one score for those branches.
    branch = BRANCH.search(title)
    base = title[:branch.start()].strip() if branch else title.strip()
    if not base or '（裏）' in base or '(裏)' in base:
        raise ValueError('ambiguous DFC title')
    marker = '（裏）' if ura else '（表）' if str(song.get('level_5')) == '10' else ''
    suffix = f'[{branch[1]}]' if branch else ''
    return (sid, ura, suffix), {'song_name': base + marker + suffix, 'id': sid}


def normalize(payload, songs, previous):
    if not isinstance(payload, dict) or payload.get('type') != 'dfc' or payload.get('level') != 10:
        raise ValueError('expected a ten-star DFC table')
    sections = payload['data']['sections']
    if not isinstance(sections, list) or len(sections) != len(GROUPS):
        raise ValueError('incomplete DFC groups')
    catalog = {int(song['id']): song for song in songs}
    aliases = identity_map(songs)
    result, seen = {}, set()
    for group in sections:
        name = GROUPS.get(group['name'])
        rows = group['songs']
        if not name or name in result or not isinstance(rows, list) or not rows:
            raise ValueError('unknown, repeated or empty DFC group')
        result[name] = []
        for item in rows:
            key, row = _row(item, catalog, aliases)
            if key in seen:
                raise ValueError(f'duplicate DFC chart {key}')
            seen.add(key)
            result[name].append(row)

    # Allow regrading and occasional removals, but reject truncated responses
    # even when newly added songs mask the loss in the overall row count.
    prior = {(canonical_song_id(row['id'], aliases), '（裏）' in row['song_name'] or '(裏)' in row['song_name'])
             for rows in previous.values() for row in rows if row.get('id') is not None}
    charts = {(sid, ura) for sid, ura, _ in seen}
    if len(prior & charts) < len(prior) * 0.95:
        raise ValueError('DFC response lost over 5% of known charts')
    return result


def publish(payload):
    from .slim import catalog as slim_catalog

    # This supplement has its own digest. No song/score rebuild is needed.
    with runtime.session('catalog') as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (NAME,))
        previous = catalog_store.read_shared_documents(cur, [NAME])[NAME]
        songs, _ = slim_catalog.catalogue_rows(cur)
        table = normalize(payload, songs, previous)
        if table != previous:
            catalog_store.write_shared_documents(cur, {NAME: table})
    print(NAME, 'published' if table != previous else 'unchanged', sum(map(len, table.values())), 'entries')
