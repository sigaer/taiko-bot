"""Render Makina UI 2.0 example pictures from synthetic display DTOs.

No native user, ledger, QQ transport or song library is read. Usage:
    python scripts/makina/render_ui2_examples.py --font /path/to/SourceHanSansCN-Medium.otf --output out/
"""
import argparse
from dataclasses import replace
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root / 'packages/taiko-application/src')]

from taiko_bot.makina.presentation import copy, render  # noqa: E402
from taiko_bot.makina.presentation.image import render_text_image  # noqa: E402
from taiko_bot.makina.presentation.models import (  # noqa: E402
    ChartDisplay, CollectionDisplay, FamilyDisplay, HistoryDisplay, LegacyDisplay, LegacyMetricDisplay,
    LegacyMilestoneDisplay, MemoryDisplay, NoticeDisplay, PracticeDisplay, ProfileDisplay, RewardDisplay,
    ScreenDisplay, StageDisplay, TitleDisplay, WeekDisplay)
from taiko_bot.makina.reason_codes import NoticeCode  # noqa: E402


def practice(number, level, track, status, name, difficulty, stars, goal, growth):
    return PracticeDisplay(number, copy.TRACKS[track], copy.STATUS[status], ChartDisplay(name, difficulty, stars), goal,
                           '游玩这张谱面并更新成绩后，查看推荐歌曲或真希奈页面自动核验。', True, growth,
                           level=copy.LEVELS[level], started=True)


def example():
    practices = (
        practice(1, 'daily', 'replay', 'completed', 'さいたま2000', '鬼谱', 7, '再游玩一次这张谱面', 2),
        practice(2, 'daily', 'discovery', 'accepted', '示例曲目 · 新谱', '困难谱', 6, '初次游玩这张谱面', 5),
        practice(3, 'daily', 'replay', 'offered', '千本桜', '鬼谱', 7, '再游玩一次这张谱面', 2),
        practice(4, 'growth', 'score_growth', 'accepted', '紅', '鬼谱', 8, '将个人最佳成绩提升到 950,000 分', 3),
        practice(5, 'growth', 'specialist', 'offered', '燎原ノ舞', '鬼谱', 10, '完成精度专项练习 · 进阶练习', 7),
        practice(6, 'stretch', 'crown', 'offered', '幽玄ノ乱', '鬼谱', 10, '获得通关皇冠', 8),
        practice(7, 'growth', 'commission', 'offered', '夏祭り', '鬼谱', 6, '将成绩等级提升到银粹', 4),
    )
    families = (
        FamilyDisplay(1, '初次相遇', '长期陪伴', '完成的有效练习', '项', 3, (
            StageDisplay('初见鼓点', 1, True, False, '初见鼓点'), StageDisplay('委托新星', 10, False, False, ''))),
        FamilyDisplay(2, '新谱探索', '探索', '首次游玩的不同谱面', '张', 34, (
            StageDisplay('初次探索', 1, True, True, ''), StageDisplay('曲库漫游', 10, True, False, ''),
            StageDisplay('曲库探险家', 30, True, False, '曲库探险家'), StageDisplay('广域探索', 60, False, False, ''),
            StageDisplay('曲库旅人', 100, False, False, '曲库旅人'))),
        FamilyDisplay(3, '回访练习', '探索', '再次游玩的不同谱面', '张', 12, (
            StageDisplay('再次相见', 1, True, False, ''), StageDisplay('熟悉的旋律', 10, True, False, ''))),
        FamilyDisplay(4, '成绩突破', '成绩', '个人最佳分数或成绩等级突破的不同谱面', '张', 6, (
            StageDisplay('初次突破', 1, True, False, ''), StageDisplay('稳定推分', 10, False, False, '推分记录者'))),
        FamilyDisplay(5, '专项研习', '专项', '完成的专项练习', '项', 4, (
            StageDisplay('初次专项', 1, True, False, ''), StageDisplay('技术研习者', 10, False, False, ''))),
        FamilyDisplay(6, '皇冠收集', '皇冠', '练习中获得皇冠的不同谱面', '张', 8, (
            StageDisplay('第一顶皇冠', 1, True, False, ''), StageDisplay('通关之路', 10, False, False, ''))),
    )
    titles = (
        TitleDisplay(1, '初次探索者', '从第一张新谱开始，慢慢拓展自己的曲库。', 60, '2026-11-02', False, '星砂兑换'),
        TitleDisplay(2, '节奏漫游者', '在不同曲目之间留下自己的节奏。', 80, '', False, '星砂兑换'),
        TitleDisplay(3, '稳定推分者', '用一次次成绩突破积累进步。', 100, '', False, '星砂兑换'),
        TitleDisplay(4, '专项研究员', '愿意花时间打磨每一项技术。', 120, '', False, '星砂兑换'),
        TitleDisplay(10, '初见鼓点', '我们的第一项练习有了成长记录。', None, '2026-10-12', False, '成长成就'),
        TitleDisplay(11, '曲库探险家', '一起探索过三十张不同的新谱。', None, '2026-11-18', True, '成长成就'),
    )
    memories = (
        MemoryDisplay(1, '第一次约好练习', '2026-10-12', '我们的第一项练习有了成长记录。', 'さいたま2000 · 鬼谱 · 7★',
                      '从这里开始呀。'),
        MemoryDisplay(2, '曲库探险家', '2026-11-18', '一起探索过三十张不同的新谱。', '', '走了好远。'))
    saitama, kurenai = ChartDisplay('さいたま2000', '鬼谱', 7), ChartDisplay('紅', '鬼谱', 8)
    rewards = (
        RewardDisplay('12-03', '练习成长', growth=2, chart=saitama),
        RewardDisplay('12-03', '阶段奖励 · 稳步前行', experience=20, sand=15),
        RewardDisplay('12-03', '羁绊成长', bond=1),
        RewardDisplay('12-01', '阶段奖励 · 渐入节奏', experience=15, sand=10),
    )
    history = (
        HistoryDisplay('12-03', copy.EVENTS['MissionCompleted'], saitama),
        HistoryDisplay('12-03', copy.EVENTS['WeeklyTier']),
        HistoryDisplay('12-02', copy.EVENTS['MissionAccepted'], kurenai),
        HistoryDisplay('12-02', copy.EVENTS['AchievementUnlocked']),
        HistoryDisplay('12-01', copy.EVENTS['PreferencesUpdated']),
        HistoryDisplay('11-30', copy.EVENTS['CycleIssued']),
    )
    names = ('有成绩记录的谱面', '涉及歌曲', '通关收藏 · CLEAR', '全连收藏 · FC', '全良收藏 · DF')
    units = ('张', '首', '张', '张', '张')

    def metrics(values):
        return tuple(LegacyMetricDisplay(name, f'{value:,} {unit}', '已核实统计范围完整') if exact else
                     LegacyMetricDisplay(name, f'已确认至少 {value:,} {unit}', '历史记录覆盖可能不完整')
                     for name, unit, (value, exact) in zip(names, units, values))

    legacy = LegacyDisplay(
        '开始与真希奈同行时已拥有', '2026-10-12 20:30', '2026-12-03 09:15', '国服成绩',
        '履历起点会永久保留；当前数量不代表历史游玩次数。',
        metrics(((1284, True), (742, True), (903, True), (311, False), (27, False))),
        metrics(((1190, True), (701, True), (856, True), (298, False), (21, False))),
        (LegacyMilestoneDisplay('成绩收藏', '百谱留痕', '100 张', '已达成 · 永久保留', True, '百谱留痕'),
         LegacyMilestoneDisplay('成绩收藏', '千谱行者', '1,000 张', '已达成 · 永久保留', True, '千谱行者'),
         LegacyMilestoneDisplay('成绩收藏', '曲海漫步', '2,000 张', '还差 716 张', False),
         LegacyMilestoneDisplay('通关收藏', '通关百谱', '100 张', '已达成 · 永久保留', True),
         LegacyMilestoneDisplay('通关收藏', '通关千谱', '1,000 张', '还差 97 张', False, '千冠之路'),
         LegacyMilestoneDisplay('全连收藏', '全连百谱', '100 张', '已达成 · 永久保留', True),
         LegacyMilestoneDisplay('全连收藏', '全连五百', '500 张', '至少确认 311 张；暂无法判断差额', False),
         LegacyMilestoneDisplay('全良收藏', '全良十谱', '10 张', '已达成 · 永久保留', True)))
    return ScreenDisplay('home', 1, 4, ProfileDisplay(7, 1010, 96, 170, 90, 4, 27, 5, 13),
                         WeekDisplay('11-30', '12-06', 64, 3, 5, '本周进行中'), practices, rewards, history,
                         len(rewards), 20, NoticeDisplay(),
                         collection=CollectionDisplay(families, titles, memories=memories), legacy=legacy)


# name, page, selected number, extra fields
PAGES = (
    ('01-home', 'home', None, {}), ('02-practices', 'practices', None, {}),
    ('03-detail-accepted', 'detail', 4, {}), ('04-detail-offered', 'detail', 6, {}),
    ('05-commissions', 'commissions', None, {}), ('06-week', 'week', None, {}),
    ('07-settle', 'settle', None, {'notice': NoticeDisplay(NoticeCode.SETTLED, completed=1)}),
    ('08-preferences', 'preferences', None, {}), ('09-growth', 'growth', None, {}), ('10-bond', 'bond', None, {}),
    ('11-history', 'history', None, {}), ('12-rewards', 'rewards', None, {}),
    ('13-achievements', 'achievements', None, {}), ('14-theme', 'theme', None, {}),
    ('15-achievement-detail', 'achievement_detail', 2, {}), ('16-shop', 'shop', None, {}),
    ('17-product', 'product', 2, {}), ('18-inventory', 'inventory', None, {}), ('19-titles', 'titles', None, {}),
    ('20-memories', 'memories', None, {}), ('21-memory-detail', 'memory_detail', 1, {}),
    ('22-legacy', 'legacy', None, {}), ('23-legacy-detail', 'legacy_detail', None, {}),
    ('24-legacy-milestones', 'legacy_milestones', None, {}), ('25-journey', 'journey', None, {}),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--font', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    base = example()
    for name, page, selected, extra in PAGES:
        reply = render(replace(base, page=page, selected_practice=selected, **extra))
        (args.output / f'{name}.png').write_bytes(render_text_image(reply, args.font).getvalue())
        (args.output / f'{name}.txt').write_text('\n\n'.join(filter(None, (reply.caption, reply.text))),
                                                 encoding='utf-8')
        print(name, 'picture layout' if reply.screen is not None else 'shared card layout')


if __name__ == '__main__':
    main()
