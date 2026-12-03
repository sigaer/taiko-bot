"""Permanent Legacy milestones; independent of Journey achievements and economy."""
from dataclasses import dataclass


RULE_VERSION = '1.0'
# Anonymous 500-principal authorized sample; see r1.3-calibration.md.
CALIBRATION = 'calibrated-authorized-sample-v1'


@dataclass(frozen=True)
class LegacyMilestone:
    id: str
    metric: str
    threshold: int
    name: str
    item_id: str | None = None


FAMILIES = (
    ('charts', '成绩收藏', (10, 50, 100, 300, 500, 1000, 1500)),
    ('songs', '曲目收藏', (10, 50, 100, 300, 500, 1000)),
    ('clear', '通关收藏', (1, 10, 30, 100, 300, 500, 1000, 1500)),
    ('fc', '全连收藏', (1, 10, 30, 50, 100, 300, 500, 1000)),
    ('df', '全良收藏', (1, 5, 10, 20, 50, 100)),
)
TITLE_MILESTONES = {
    ('charts', 100): 'legacy_library_collector',
    ('charts', 500): 'legacy_library_archivist',
    ('fc', 50): 'legacy_combo_archive',
    ('df', 10): 'legacy_perfect_archive',
    ('songs', 300): 'legacy_taiko_traveler',
}
MILESTONES = tuple(
    LegacyMilestone(f'legacy_{metric}_{threshold}', metric, threshold,
                    f'{name} · {threshold}', TITLE_MILESTONES.get((metric, threshold)))
    for metric, name, thresholds in FAMILIES for threshold in thresholds
)
# Kept in code alongside the milestones so package and runtime use one catalog.
# Existing public numbers and shop quotes remain unchanged.
TITLE_ROWS = (
    (18, 'legacy_library_collector', '曲库藏家', '履历里程碑 · 已确认一百张成绩谱面。', None),
    (19, 'legacy_library_archivist', '曲库典藏家', '履历里程碑 · 已确认五百张成绩谱面。', None),
    (20, 'legacy_combo_archive', '全连名录', '履历里程碑 · 已确认五十张全连收藏。', None),
    (21, 'legacy_perfect_archive', '全良名录', '履历里程碑 · 已确认十张全良收藏。', None),
    (22, 'legacy_taiko_traveler', '太鼓旅人', '履历里程碑 · 已确认三百首歌曲。', None),
)
