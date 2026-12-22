"""Goal reward tables, weekly extras and the achievements and titles that go with them.

Kept in code, like the legacy catalog, so package and runtime use one source and
the immutable v1 rule snapshots stay as they are. A table applies from its own
Monday until the next one starts. Never edit a published table: add another.
"""

TABLES = (
    dict(version='makina.goal-rewards/1.0.0', starts='2026-12-21',
         # EXP and star sand are always equal. cap is the week's total for goals; extras come on top.
         cap=100,
         levels=dict(daily={'pass': 3, 'gold': 5}, growth={'pass': 6, 'gold': 10}, stretch={'pass': 12, 'gold': 20}),
         extras=(('first_play', '开场鼓点', '本周第一次练习', 5),
                 ('two_weeks', '连周同行', '上周也一起练习过', 5),
                 ('three_levels', '三档齐鸣', '轻松、适当、挑战各达成一个', 10),
                 ('three_golds', '金色三重奏', '三张谱面拿到金合格', 15))),
)

FAMILIES = (
    ('gold_pass', '成绩', '金合格', '拿到金合格的不同目标', '个',
     ((1, '第一枚金合格'), (10, '金槌鼓手', 'gold_drummer'), (30, '金合格收藏家', 'gold_collector'), (100, '满堂金色'))),
    ('stretch_pass', '成绩', '挑战达成', '达成的不同挑战目标', '个',
     ((1, '迎难而上'), (10, '越级挑战者', 'bold_challenger'), (30, '挑战常客'))),
    ('three_level_week', '长期陪伴', '三档齐鸣周', '轻松、适当、挑战都有达成的周数', '周',
     ((1, '三色鼓点'), (4, '三色鼓手', 'three_color_drummer'), (12, '三色满堂'))),
)

TITLE_ROWS = (
    (23, 'sand_sprout', '星砂新芽', '用攒下的第一捧星砂，换来第一枚称号。', 30),
    (24, 'gold_drummer', '金槌鼓手', '十个推荐目标拿到了金合格。', None),
    (25, 'gold_collector', '金合格收藏家', '三十个推荐目标拿到了金合格。', None),
    (26, 'bold_challenger', '越级挑战者', '达成了十个挑战目标。', None),
    (27, 'three_color_drummer', '三色鼓手', '有四周把轻松、适当、挑战都达成了一遍。', None),
    (28, 'starlit_festival', '星夜祭典', '把一整季的星砂，点成一夜的灯火。', 800),
)
