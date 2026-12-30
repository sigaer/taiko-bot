"""Apply verified Wiki renames to overseas songs and their derived display names."""

from collections import Counter
from dataclasses import dataclass

from taiko_bot.offline.catalog_chart_policy import is_double_song


@dataclass(frozen=True)
class Rename:
    old: str
    new: str
    mirror: bool

    def apply(self, row, jp, display=None):
        if row.get(jp) == self.old:
            row[jp] = self.new
        if display and self.mirror and row.get(display) == self.old:
            row[display] = self.new


def _unique_titles(wiki):
    titles = {}
    for row in wiki or ():
        number = str(row.get('songNo'))
        if not number.isascii() or not number.isdigit():
            continue
        title = row.get('title')
        if (number in titles or 'NAC' not in (row.get('version') or [])
                or not isinstance(title, str) or title.strip() in ('', '-')
                or title.startswith('【双打】')):
            titles[number] = None
        else:
            titles[number] = title
    return titles


def sync_wiki_titles(rows, raw, previous_wiki, wiki):
    """Compare successive live snapshots, never infer a typo from fuzzy similarity."""
    if not wiki:
        return {}
    previous, current = _unique_titles(previous_wiki), _unique_titles(wiki)
    sources = {row['id']: row for row in raw}
    # Rating keys use titles. A correction must not claim another chart's key.
    occupied = {row.get('song_name_jp') for row in rows}
    targets = Counter(current.values())
    changes = {}
    for song in rows:
        sid = song['id']
        number = str(song.get('nijiiro_id'))
        old, new = song.get('song_name_jp'), current.get(number)
        if not old or not new or old == new or previous.get(number) != old:
            continue
        if targets[new] != 1 or new in occupied:
            continue
        cn = song.get('arcade_availability', {}).get('cn', {})
        if (str(song.get('shelf_status')) != '1' or cn.get('status') != 'absent'
                or cn.get('last_seen_at') or is_double_song(song)):
            continue
        source = sources.get(sid, {})
        if source.get('song_name_jp') != old:
            continue
        mirror = song.get('song_name') == source.get('song_name') == old
        changes[sid] = Rename(old, new, mirror)
        changes[sid].apply(song, 'song_name_jp', 'song_name')
    return changes


def rename_ratings(ratings, changes):
    """Keep the key and chart label together, including the separate ura chart."""
    keys = {}
    for key, row in ratings.items():
        change = changes.get(row.get('id'))
        if not change:
            continue
        suffix = '(裏)' if str(row.get('level')) == '5' else ''
        old, new = change.old + suffix, change.new + suffix
        if key == old:
            if new in ratings or new in keys.values():
                raise ValueError(f'Rating title already in use: {new}')
            keys[key] = new
        if row.get('曲名') == old:
            row['曲名'] = new
        if change.mirror and row.get('song_name_cn') == change.old:
            row['song_name_cn'] = change.new
    if keys:
        # The publisher derives chart ordinals from insertion order.
        ordered = {keys.get(key, key): row for key, row in ratings.items()}
        ratings.clear()
        ratings.update(ordered)


def rename_shared_titles(cur, changes):
    """Read inside the publication transaction, serialized with add_song_alias."""
    from . import catalog_store

    cur.execute("SELECT 1 FROM da2_catalog.shared_dataset WHERE name='song_alias.json' FOR UPDATE")
    updated = {}
    for name in ('song_alias.json', 'taiko_goku_onis.json', 'taiko_goku_all_levels_stream.json'):
        rows = catalog_store.read_shared_value(cur, name)
        for row in rows:
            change = changes.get(row.get('id'))
            if change:
                before = dict(row)
                if name == 'song_alias.json':
                    change.apply(row, 'song_name_jp')
                else:
                    change.apply(row, 'title_jp', 'title_cn')
                if before != row:
                    updated[name] = rows
    return updated
