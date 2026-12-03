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
    ChartDisplay, CollectionDisplay, FamilyDisplay, MemoryDisplay, NoticeDisplay, PracticeDisplay, ProfileDisplay,
    ScreenDisplay, StageDisplay, TitleDisplay, WeekDisplay)


def practice(number, level, track, status, name, difficulty, stars, goal, growth):
    return PracticeDisplay(number, copy.TRACKS[track], copy.STATUS[status], ChartDisplay(name, difficulty, stars), goal,
                           '接受练习后游玩这张谱面，更新成绩后核验进度。', True, growth, level=copy.LEVELS[level])


def example():
    practices = (
        practice(1, 'daily', 'replay', 'completed', 'さいたま2000', '鬼谱', 7, '再游玩一次这张谱面', 2),
        practice(2, 'daily', 'discovery', 'accepted', '示例曲目 · 新谱', '困难谱', 6, '初次游玩这张谱面', 5),
        practice(3, 'daily', 'replay', 'offered', '千本桜', '鬼谱', 7, '再游玩一次这张谱面', 2),
        practice(4, 'growth', 'score_growth', 'accepted', '紅', '鬼谱', 8, '将个人最佳成绩提升到 950,000 分', 3),
        practice(5, 'growth', 'specialist', 'offered', '燎原ノ舞', '鬼谱', 10, '完成精度专项练习 · 进阶练习', 7),
        practice(6, 'stretch', 'crown', 'offered', '幽玄ノ乱', '鬼谱', 10, '获得通关皇冠', 8),
    )
    families = (
        FamilyDisplay(2, '新谱探索', '探索', '首次游玩的不同谱面', '张', 34, (
            StageDisplay('初次探索', 1, True, False, ''), StageDisplay('曲库漫游', 10, True, False, ''),
            StageDisplay('曲库探险家', 30, True, False, '曲库探险家'), StageDisplay('广域探索', 60, False, False, ''))),
        FamilyDisplay(4, '成绩突破', '成绩', '个人最佳分数或成绩等级突破的不同谱面', '张', 6, (
            StageDisplay('初次突破', 1, True, False, ''), StageDisplay('稳定推分', 10, False, False, '推分记录者'))),
    )
    titles = (
        TitleDisplay(1, '初次探索者', '从第一张新谱开始，慢慢拓展自己的曲库。', 60, '11-02', False),
        TitleDisplay(2, '节奏漫游者', '在不同曲目之间留下自己的节奏。', 80, '', False),
        TitleDisplay(3, '稳定推分者', '用一次次成绩突破积累进步。', 100, '', False),
        TitleDisplay(10, '初见鼓点', '我们的第一项练习有了成长记录。', None, '10-12', False),
        TitleDisplay(11, '曲库探险家', '一起探索过三十张不同的新谱。', None, '11-18', True),
    )
    memories = (MemoryDisplay(1, '第一次约好练习', '10-12', '我们的第一项练习有了成长记录。', '', '从这里开始呀。'),
                MemoryDisplay(2, '曲库探险家', '11-18', '一起探索过三十张不同的新谱。', '', '走了好远。'))
    return ScreenDisplay('home', 1, 4, ProfileDisplay(7, 1010, 96, 170, 90, 4, 27, 5, 13),
                         WeekDisplay('11-30', '12-06', 64, 3, 5, '本周进行中'), practices, (), (), 0, 0, NoticeDisplay(),
                         collection=CollectionDisplay(families, titles, memories=memories))


PAGES = (('01-home', 'home', None), ('02-practices', 'practices', None), ('03-detail-accepted', 'detail', 4),
         ('04-detail-offered', 'detail', 6), ('05-achievements', 'achievements', None), ('06-shop', 'shop', None),
         ('07-inventory', 'inventory', None), ('08-memories', 'memories', None))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--font', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    base = example()
    for name, page, selected in PAGES:
        reply = render(replace(base, page=page, selected_practice=selected))
        (args.output / f'{name}.png').write_bytes(render_text_image(reply, args.font).getvalue())
        (args.output / f'{name}.txt').write_text(reply.text, encoding='utf-8')
        print(name, 'picture layout' if reply.screen is not None else 'shared card layout')


if __name__ == '__main__':
    main()
