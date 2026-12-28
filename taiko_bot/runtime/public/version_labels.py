"""Short, display-only labels for same-title song choices."""
from collections import defaultdict
from pathlib import PurePosixPath

from taiko_application.query.song_matching import normalize_song_query


# Only translate known chart suffixes. Never show raw filenames or asset hashes.
_VARIANTS = {
    'kanjani no shiwake eight chart': '関ジャニの仕分け∞版',
    'new audio chart': '新音源版',
    'old audio chart': '旧音源版',
    'new version': '新版',
    'old version': '旧版',
    'old chart': '旧谱',
    'cover': '翻唱版',
    'oira version': 'Oira 版',
    'idolmaster version': '偶像大师版',
    'nijisanji': '彩虹社版',
    'tvxq version': '东方神起版',
}


def _variant(song):
    path = PurePosixPath(str(song.get('tja_path') or '').replace('\\', '/'))
    stem = path.stem.casefold()
    for suffix, label in _VARIANTS.items():
        if stem.endswith(' ' + suffix):
            return label
    difficulties = song.get('ourtaiko_difficulties') or ()
    if isinstance(difficulties, list) and difficulties and all(
        isinstance(item, dict) and item.get('side') in ('p1', 'p2') for item in difficulties
    ):
        return '双人谱'
    if stem and stem == path.parent.name.casefold():
        return '常规版'
    return ''


def _chart(song, inner):
    combos = song.get('max_combo')
    courses = [(5, '里'), (4, '鬼')] if inner else [(4, '鬼'), (5, '里')]
    for number, name in (*courses, (3, '松'), (2, '竹'), (1, '梅')):
        level = str(song.get(f'level_{number}'))
        if not level.isdecimal() or not 1 <= int(level) <= 10:
            continue
        count = str(combos[number - 1]) if isinstance(combos, list) and len(combos) >= number else ''
        combo = f' {count}连' if count.isdecimal() and int(count) > 0 else ''
        return f'{name}★{level}{combo}'
    return ''


def build_version_labels(songs, titles):
    """Keep only compact strings for duplicates in the visible catalog snapshot."""
    groups = defaultdict(list)
    for sid, title in titles.items():
        groups[normalize_song_query(title)].append(sid)
    duplicates = {sid for ids in groups.values() if len(ids) > 1 for sid in ids}
    records = {int(row['id']): row for row in songs if int(row['id']) in duplicates}
    labels = {}
    for ids in groups.values():
        if len(ids) < 2:
            continue
        variants = {sid: _variant(records[sid]) for sid in ids}
        subtitles = {sid: ' '.join(str(records[sid].get('subtitle') or '').strip(' -').split())
                     for sid in ids}
        distinct_subtitles = len(set(subtitles.values())) > 1
        for sid in ids:
            version = variants[sid]
            if version in ('', '常规版') and distinct_subtitles and subtitles[sid]:
                credit = subtitles[sid].split('/')[0].strip()
                if len(credit) > 22:
                    credit = credit.split('feat. ')[-1].strip()
                if credit and (len(credit) <= 22 or not version):
                    version = credit if len(credit) <= 22 else credit[:21] + '…'
            labels[sid] = tuple(' · '.join(filter(None, (version, _chart(records[sid], inner))))
                                for inner in (False, True))
    return labels
