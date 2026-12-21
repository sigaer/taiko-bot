"""Standalone synthetic host smoke. Run once per center/client Core in bounded QA."""
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from sakura_taiko_core.parser.v2_dataset import REQUIRED_DATASET_FIELDS
from sakura_taiko_core.rating.v2 import V2_DIM_COLUMNS
from taiko_bot.dimension_recommendation import WIDE, candidates, select


def smoke(root, profile):
    os.chdir(root)
    os.environ.update(TAIKO_BOT_ROOT=str(root), TAIKO_CENTER_ROOT=str(root))
    (root / 'songs').mkdir()
    fonts = root / 'assets/fonts'
    fonts.mkdir(parents=True)
    font = next(p for p in (Path('/usr/share/fonts/SourceHanSansCN-Medium.otf'),
                            Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
                            Path('/usr/share/fonts/truetype/arphic/uming.ttc')) if p.exists())
    (fonts / 'DDFont.ttf').symlink_to(font)
    merged = [dict(id=i, song_name=f'Song {i}', song_name_jp=f'Song {i}', level_4=8)
              for i in range(100, 145)]
    # Enriched metadata can contain an overseas-only song or an unimplemented course.
    for song in merged:
        sid = song['id']
        cn = {'status': 'available', 'levels': {'4': 8}}
        if sid == 125:
            cn = {'status': 'absent', 'levels': {}}
        elif sid == 126:
            cn['levels'] = {'3': 6}
        song['arcade_availability'] = {'cn': cn}
    (root / 'songs/song_data.json').write_text(json.dumps(merged))
    (root / 'songs/song_data_raw.json').write_text(json.dumps(merged))
    with (root / 'songs/constants_id_v2.csv').open('w') as file:
        writer = csv.DictWriter(file, fieldnames=REQUIRED_DATASET_FIELDS)
        writer.writeheader()
        for item in merged:
            row = dict.fromkeys(REQUIRED_DATASET_FIELDS, 8)
            writer.writerow(dict(row, id=item['id'], title=item['song_name'], difficulty='oni', totalNotes=100))
        writer.writerow(dict(row, id=146, title="Zero complex", difficulty="hard", totalNotes=100, complex=0))
    records = [dict(song_no=i, level=4, good_cnt=99 if i < 120 else 83, ng_cnt=1)
               for i in range(100, 125)]
    import nonebot
    nonebot.init()
    host = SimpleNamespace(profile=lambda: profile, feature_on=lambda _: None)
    with patch.dict(sys.modules, {'taiko_bot.runtime.player.entry': host}):
        from taiko_bot.runtime.player import recommendation as bot
    from taiko_bot.runtime.player.center import taikob_v2_data
    snapshot = taikob_v2_data._load_fallback_snapshot()
    private = SimpleNamespace(current={'songs': records}, current_failure=None,
                              authorized_target=SimpleNamespace(user_id=1))
    assert bot.parse('推荐歌曲 体力 7').basis == 'stamina'
    assert bot.parse('推荐歌曲 全连').target_key == 'full_combo'
    assert bot.parse('推荐歌曲 V2 体力').limit == 20
    assert bot.parse('推荐歌曲 v2') == bot.parse('推荐歌曲 v2 综合')
    assert bot.parse('推荐歌曲 V2').limit == 20
    for alias in ('综合', '综合Rating', '综合rating', 'rating'):
        assert isinstance(bot.parse(f'推荐歌曲 v2 {alias} 6'), bot.dimension_rec.OverallRatingRequest)
    assert bot.parse('推荐歌曲 综合 7').basis == 'rating'
    for tail in ('v2 综合 0', 'v2 综合 51', 'v2 综合 six', 'v2 综合 6 多余'):
        assert bot.parse('推荐歌曲 ' + tail).kind == 'text'
    for text in ('v2 大歌力', 'v2 爆发 0', 'v2 手速 51', 'v2 精度 5 多余'):
        assert bot.parse('推荐歌曲 ' + text).kind == 'text'
    with patch.object(taikob_v2_data, 'load_v2_snapshot', return_value=snapshot):
        overall = bot.parse('推荐歌曲 v2 综合 6')
        growth = bot.dimension_rec.recommend(records, overall, profile)
        assert len(growth.rows) == 6
        assert all(r['rating_gain'] > 0 and r['song_id'] < 120 for r in growth.rows)
        default = bot.parse('推荐歌曲 v2')
        assert bot.dimension_rec.recommend(records, default, profile).rows[:6] == growth.rows
        default_image = bot.execute_recommendation(bot.prepare_result(default, private, None))
        assert default_image.payload.startswith(b'\x89PNG')
        prepared = bot.prepare_result(overall, private, None)
        assert bot.execute_recommendation(prepared).payload.startswith(b'\x89PNG')
        if os.environ.get('QA_EVIDENCE_DIR'):
            (Path(os.environ['QA_EVIDENCE_DIR']) / f'overall-rating-{profile}.png').write_bytes(prepared.image)
        if profile == 'center':
            # The server's switch: the same command, as the easiest next gains.
            uneven = [dict(song_no=i, level=4, good_cnt=99 - (i - 100) % 10, ng_cnt=1) for i in range(100, 125)]
            player = SimpleNamespace(current={'songs': uneven}, current_failure=None,
                                     authorized_target=SimpleNamespace(user_id=1))
            with patch.dict(os.environ, {'TAIKO_V2_OVERALL': 'ease'}):
                eased = bot.dimension_rec.recommend(uneven, default, profile)
                assert eased.rows and all('tightest_margin' in r for r in eased.rows)
                assert all(r['song_id'] not in (125, 126) for r in eased.rows)
                eased_image = bot.prepare_result(default, player, None)
                assert bot.execute_recommendation(eased_image).payload.startswith(b'\x89PNG')
                if os.environ.get('QA_EVIDENCE_DIR'):
                    (Path(os.environ['QA_EVIDENCE_DIR']) / 'overall-ease-center.png').write_bytes(eased_image.image)
            assert bot.dimension_rec.recommend(records, default, profile).rows[:6] == growth.rows
        for axis in V2_DIM_COLUMNS:
            request = bot.parse(f'推荐歌曲 v2 {axis} 6')
            rows = bot.dimension_rec.recommend(records, request, profile).rows
            assert all(r["song_id"] not in (125, 126) for r in rows), axis
            assert len(rows) == 6 and sum(r['is_unplayed'] for r in rows) == 3, axis
            assert all(r['song_id'] >= 120 for r in rows)
            if axis == '爆发':
                prepared = bot.prepare_result(request, private, None)
                assert bot.execute_recommendation(prepared).payload.startswith(b'\x89PNG')
        private.current = {'songs': []}
        overall_empty = bot.execute_recommendation(bot.prepare_result(overall, private, None))
        assert (overall_empty.kind, overall_empty.payload) == ('text', '暂时没有适合的练习曲')
        reply = bot.execute_recommendation(bot.prepare_result(request, private, None))
        assert (reply.kind, reply.payload) == ('text', '暂时没有适合的练习曲')
        private.current = {'songs': [dict(song_no=146, level=3, good_cnt=78, ng_cnt=5)]}
        reply = bot.execute_recommendation(bot.prepare_result(request, private, None))
        assert (reply.kind, reply.payload) == ('text', '暂时没有适合的练习曲')
        private.current = {'songs': [dict(song_no=i, level=4, good_cnt=100) for i in range(100, 145)]}
        overall_empty = bot.execute_recommendation(bot.prepare_result(overall, private, None))
        assert (overall_empty.kind, overall_empty.payload) == ('text', '暂时没有适合的练习曲')
        reply = bot.execute_recommendation(bot.prepare_result(request, private, None))
        assert (reply.kind, reply.payload) == ('text', '暂时没有适合的练习曲')
    # An unrateable play must not reappear as a discovery under its duplicate ID.
    pool = candidates(records + [dict(song_no=200, level=4)], snapshot.song_map,
                      {(126, 4), (127, 4)}, {200: 126, 126: 126},
                      'v2-center-20261010', '体力')
    assert [r['song_id'] for r in select(pool, 50, WIDE).rows] == [127]


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory:
        smoke(Path(directory), sys.argv[1])
    print(f'{sys.argv[1]} six-axis smoke passed')
