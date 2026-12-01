"""Deterministic synthetic players/catalog; no production snapshots."""
from taiko_bot.recommendation_pilot.cohort import RATING_DEFINITION, SCORE_DEFINITION


def aggregate():
    return dict(schemaVersion='bot-cohort-v1', catalogRevision='synthetic-catalog-v1',
                scoreDefinition=SCORE_DEFINITION,
                identities=[dict(songId=i, level=4, canonicalChartId=f'synthetic:{i}:4') for i in (21, 22, 23)],
                rows=[dict(canonicalChartId=f'synthetic:{i}:4', ratingDefinition=RATING_DEFINITION,
                           ratingPosition=dict(low=8, high=12), distinctPlayerCount=60,
                           effectiveSampleSize=45, scoreQ25=850000, scoreQ50=900000,
                           scoreQ75=950000, medianCI=[890000, 910000],
                           observed=dict(denominator=60, clear=50, fc=20, df=3), coverage=.8,
                           modelVersion='synthetic-v1', snapshotRevision='synthetic-r1') for i in (21, 22, 23)])


def model_rows():
    return [dict(song_id=i, level=4, title=f'Synthetic {i}', score=800000,
                 target_score=1000000 if i == 21 else 920000, target_key='ziya',
                 is_unplayed=False, is_in_strict_range=True) for i in (21, 22, 23)]


def catalog():
    songs = {}
    for i in range(1, 49):
        songs[str(i)] = dict(id=i, level=4 if i % 5 else 5, song_name_cn=f'Synthetic {i}',
                            score=8 + i % 4 * .05, combo=1000,
                            **{'复合处理': 50 + i % 5, '平均密度': 50 + i % 5,
                               '瞬间密度': 55 + i % 5, '叩き分け': 45 + i % 5, 'BPM变化': 5})
    return dict(songs=songs, const_table=dict(const_to_score={'8.0': 10.0, '9.0': 11.0}))


def records(variant=0):
    return [dict(song_no=i, level=4 if i % 5 else 5, good_cnt=850 + (i * 3 + variant * 11) % 100,
                 ok_cnt=20, ng_cnt=10, high_score=800000 + i * 1000,
                 full_combo_cnt=0, dondaful_combo_cnt=0) for i in range(1, 26)]
