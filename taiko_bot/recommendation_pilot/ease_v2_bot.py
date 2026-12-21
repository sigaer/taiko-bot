"""Text entry for the V2 ease pilot: `推荐歌曲 试点 v2 [数量]`, center Bot only.

Off unless TAIKO_V2_EASE_PILOT=1. It reads the same authorized scores and
catalogue as `推荐歌曲 v2`, shows where each pick sits in that unchanged list,
and writes nothing.
"""
import os
import re

from taiko_bot import overall_rating_recommendation as control
from . import ease_v2
from .bot import _safe_title

USAGE = '用法：推荐歌曲 试点 v2 [数量]，数量为 1～20，默认 10。'
DISABLED = 'V2 试点尚未启用；原推荐命令仍可使用。'
COURSES = {3: '松', 4: '鬼', 5: '里'}
REASONS = ((ease_v2.NO_GAIN, '打满也不到 +0.01'), (ease_v2.ACCURACY, '所需精度超出已有实绩'),
           (ease_v2.DIMENSION, '六维要求超出已有实绩'), (ease_v2.NO_COMPARABLE, '未游玩且同定数实绩不足'),
           (ease_v2.NO_VALID_RESULT, '打过但没有有效成绩'))


def parse(tail):
    parts = tail.split()
    if len(parts) not in (2, 3) or parts[0] != '试点' or parts[1].lower() != 'v2':
        raise ValueError(USAGE)
    count = parts[2] if len(parts) == 3 else '10'
    if not re.fullmatch(r'[1-9][0-9]?', count) or int(count) > 20:
        raise ValueError(USAGE)
    return int(count)


def center_inputs():
    """The snapshot, identity map, CN shelf and full-score references `推荐歌曲 v2` uses."""
    from taiko_bot.regional_progress import read_catalog
    from taiko_bot.runtime.player.center.recommendation_support.duplicate_versions import SONG_DATA_PATH
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    from taiko_bot.runtime.player.center.taikob_v2 import _calc_full_score_refs_for_snapshot
    from taiko_bot.runtime.player.center.taikob_v2_data import load_v2_snapshot
    snapshot = load_v2_snapshot()
    defaults, _ = identity_inputs()
    regional = read_catalog(SONG_DATA_PATH, 'cn')
    refs = _calc_full_score_refs_for_snapshot(snapshot.revision, tuple(snapshot.song_map.values()))
    return snapshot.song_map, regional, defaults, refs


def offered(regional):
    """The pilot's candidates: the CN shelf's Oni and Ura charts, and the Hard chart of each of its songs.

    The shelf list itself stays Oni and Ura, as the control and the progress commands read it.
    """
    return set(regional.charts) | {(song_id, 3) for song_id, song in regional.songs.items()
                                   if song.get('level_3') not in (None, '-')}


def _percent(value):
    return f'{value * 100:.2f}%'


def _share(value):
    return f'{round(value * 100) + 0}%'  # + 0: never "-0%"


def render(result, control_rows, stars):
    lines = ['推荐试点 v2 · 最容易提分（候选对照，原推荐不变）']
    if not result.rows:
        lines.append('按你现有的实绩，暂时没有余量内就能让综合 +0.01 的谱面。')
    else:
        lines.append(f'当前综合 {result.current_rating:.2f}。每首的目标是让综合 +0.01 所需的最低精度，'
                     '按离你已有实绩的余量从大到小排。')
    places = {(row['song_id'], row['level']): place for place, row in enumerate(control_rows, 1)}
    shared = 0
    for number, row in enumerate(result.rows, 1):
        key = row['song_id'], row['level']
        place = places.get(key)
        shared += place is not None
        star = stars.get(key)
        course = COURSES[row['level']] + (f' {star}★' if star not in (None, '-') else '')
        current = '未游玩' if row['is_unplayed'] else _percent(row['accuracy'])
        lines.append(f"{number}. {_safe_title(row['title'])}（{course}，ID {row['song_id']}）")
        lines.append(f"   精度 {current} → {_percent(row['target_accuracy'])}"
                     f"｜余量：精度 {_share(row['accuracy_ease'])}，六维 {_share(row['dimension_ease'])}"
                     f"（最紧 {row['tightest_dimension']} {_share(row['tightest_margin'])}）"
                     f"｜原 v2 {'第 %d 位' % place if place else '未入选'}")
    if result.rows:
        lines.append(f'共 {result.eligible} 首候选，显示 {len(result.rows)} 首，'
                     f'其中 {shared} 首也在原 v2 前 {len(control_rows)}。')
    left_out = [f'{label} {result.excluded[reason]}' for reason, label in REASONS if result.excluded.get(reason)]
    if left_out:
        lines.append('未入选：' + '；'.join(left_out) + '。')
    lines.append('目标只供练习参考，不是成功率估计。')
    return '\n'.join(lines)


def handle(tail, *, current, verify):
    if os.getenv('TAIKO_V2_EASE_PILOT') != '1':
        return DISABLED
    try:
        limit = parse(tail)
    except ValueError as error:
        return str(error)
    songs, regional, defaults, refs = center_inputs()
    records = current.get('songs', [])
    rules = (defaults, 'v2-center-20261010', refs)
    result = ease_v2.recommend(records, songs, offered(regional), *rules, limit)
    control_rows = control.recommend(records, songs, regional.charts, *rules, 20).rows
    stars = {(row['song_id'], row['level']): regional.songs.get(row['song_id'], {}).get(f"level_{row['level']}")
             for row in result.rows}
    verify()
    return render(result, control_rows, stars)
